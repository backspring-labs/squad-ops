"""The two credential runbooks are held to the registry, the services and the realm's lifetimes (#3546).

`docs/ops/credential_rotation.md` listed 12 of the deploy's credentials while the registry held 17:
the worker's client secret was in the registry and in neither document. And no page said how long
a token lasts, so the lifetimes lived in the realm exports and in nobody's runbook.
"""

from __future__ import annotations

import asyncio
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
from squadops.auth.models import AuthUnavailableError, TokenExpiredError, TokenValidationError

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


def _blocks(section: str) -> list[str]:
    """The commands of the rotation page's one section whose heading starts so, as they are pasted."""
    page = _ROTATION.read_text(encoding="utf-8")
    [body] = re.findall(rf"^## {re.escape(section)}.*?\n(.*?)(?=^## |\Z)", page, re.S | re.M)
    return re.findall(r"```bash\n(.*?)```", body, re.S)


def _step_that_runs(command: str) -> int:
    """The number of the rotation page's one step whose commands hold ``command``."""
    [step] = [n for n in range(1, 11) if command in "".join(_blocks(f"{n}. "))]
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
    assert _step_that_runs("up -d --wait postgres") == roles + 1


def test_the_restart_begins_with_what_the_undo_needs_and_waits_for_it():
    """The undo takes this line, then changes RabbitMQ and Keycloak. Bugs caught, each seen on throwaway
    servers: with no ``--wait``, the next command found no RabbitMQ and stopped; and with the workflow
    server's line first, as the page had it, Postgres was made again under a Keycloak that still had
    the old password."""
    first = _blocks("8. ")[0].splitlines()[0]

    assert first.startswith("docker compose up -d --wait postgres ")
    assert {"postgres", "rabbitmq", "squadops-keycloak"} <= _started(first)[0]


def _own_shell(**given: str) -> dict[str, str]:
    """This shell's environment with none of a deploy's credentials, which the tool refuses."""
    return {**{k: v for k, v in os.environ.items() if k not in _registered()}, **given}


def test_the_undo_goes_back_however_often_and_keeps_the_values_it_replaces(tmp_path):
    """The page's own commands, run in a checkout of their own. Bugs caught: the undo put the old
    ``.env`` over the new one, as the page had it until 2026-12-24, and Keycloak's administrator may have
    the new password by then, with its one copy gone; pasted twice, it kept the old values as the new
    ones, or put the new ones back; and with a restart that was cut short, its next step found no
    database (throwaway servers, 2026-12-24), so it starts that one, with the old values."""
    for name in (
        "scripts/dev/ops/deploy_credentials.py",
        "src/squadops/bootstrap/setup/credentials.py",
        "infra/deploy_credentials.json",
    ):
        (tmp_path / name).parent.mkdir(parents=True)
        shutil.copy(_REPO / name, tmp_path / name)
    (tmp_path / ".env").write_text("")
    (tmp_path / "backup").mkdir()
    (tmp_path / "docker").write_text(
        '#!/bin/sh\necho "$* with $(sed -n s/^KEYCLOAK_ADMIN_PASSWORD=//p .env)" >> docker.log\n'
    )
    (tmp_path / "docker").chmod(0o755)
    [keep] = [li for li in "".join(_blocks("1. ")).splitlines() if li.startswith("cp -p .env ")]
    [val] = [li for li in "".join(_blocks("2. ")).splitlines() if li.startswith("val() ")]
    [undo, admin] = _blocks("Undo")
    script = f"""set -e
        tool() {{ python3 scripts/dev/ops/deploy_credentials.py "$@" > /dev/null; }}
        {val}
        both() {{ val KEYCLOAK_ADMIN_PASSWORD; cat secrets/keycloak_admin_password.txt; echo; }}
        tool ensure --existing no; {keep}; both
        tool rotate --only KEYCLOAK_ADMIN_PASSWORD; tool ensure; both
        for time in 1 2; do
        {{ {undo} }} > /dev/null
        done
        both; {admin.partition("|")[0]}
        """

    def ran(script: str, **given: str) -> subprocess.CompletedProcess:
        shell = _own_shell(PATH=f"{tmp_path}:{os.environ['PATH']}", **given)
        return subprocess.run(
            ["bash", "-c", script], cwd=tmp_path, env=shell, capture_output=True, text=True
        )

    whole = ran(script, B="backup")

    assert whole.returncode == 0, whole.stderr
    first, _, new, *_ = whole.stdout.splitlines()
    assert first != new
    assert whole.stdout.splitlines() == [first, first, new, new, first, first, new]
    started = (tmp_path / "docker.log").read_text()
    assert started.splitlines() == [f"compose up -d --wait postgres with {first}"] * 2
    # And in a shell where nobody set B, no command of it changes anything. One that is pasted goes on
    # to the next command after an error, so each is tried by itself.
    held = (tmp_path / ".env").read_text()
    for command in undo.replace("&&\n", "&& ").splitlines():
        assert ran(command).returncode != 0
    assert (tmp_path / ".env").read_text() == held
    assert (tmp_path / "docker.log").read_text() == started


def test_the_undo_brings_keycloak_to_its_database_before_it_changes_anything_there():
    """Bug caught: the undo took the steps in their own order. Where the restart had been cut off after
    Postgres, Keycloak still had the old database password, and the undo stopped at step 4 with ten
    values wrong (throwaway servers, 2026-12-24)."""
    prose = " ".join(_ROTATION.read_text(encoding="utf-8").partition("\n## Undo\n")[2].split())

    assert (
        "step 7, the first line of step 8, step 3, this in place of step 4, step 5, step 6, and all"
        " of step 8."
    ) in prose


@pytest.mark.parametrize(
    ("has_val", "first", "taken"),
    [(True, "true", True), (False, "true", False), (True, "false", False)],
    ids=["as step 2 left it", "a new shell", "its first command refused"],
)
def test_the_roles_step_ends_with_alter_role_only_when_all_of_it_worked(
    tmp_path, has_val, first, taken
):
    """The page gives that last line as the sign to go on. Bugs caught: the block pasted in another
    shell, where ``val`` isn't defined. Postgres takes an empty password as none, answers ``ALTER
    ROLE``, and lets nobody in as ``squadops`` any more. The other databases' roles refused, and the
    last one changed after it all the same. And the last one refused, with step 8 taken: ``psql``
    reads on after an error in what it is given, and ends 0, unless it is told to stop."""
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=an-invented-one\n")
    (tmp_path / "docker").write_text(
        '#!/bin/sh\ncase "$*" in *" psql -v ON_ERROR_STOP=1 "*) ;; *) exit 9 ;; esac\n'
        'echo "$1 with $NEW"; cat > /dev/null\n'
    )
    (tmp_path / "docker").chmod(0o755)
    roles = tmp_path / "scripts" / "dev" / "ops" / "ensure_test_database.sh"
    roles.parent.mkdir(parents=True)
    roles.write_text(first)
    [val] = [li for li in "".join(_blocks("2. ")).splitlines() if li.startswith("val() ")]
    [step] = _blocks("7. ")

    ran = subprocess.run(
        ["bash", "-c", f"{val if has_val else ''}\n{step}"],
        cwd=tmp_path,
        env=_own_shell(PATH=f"{tmp_path}:{os.environ['PATH']}"),
        capture_output=True,
        text=True,
    )

    assert ran.stdout == ("exec with an-invented-one\n" if taken else "")
    assert (ran.returncode == 0) is taken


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
    [
        TokenExpiredError("Token has expired"),
        TokenValidationError("bad signature"),
        AuthUnavailableError("away"),
    ],
    ids=["expired", "invalid", "not checked"],
)
def test_the_lifetimes_page_quotes_the_apis_own_answers(raised):
    """The page tells a client's author the exact code and message. They are read from the
    middleware here, so the page can't keep an answer the API stopped giving."""
    status, code, message, _headers = token_refusal(raised)
    text = " ".join(_LIFETIMES.read_text(encoding="utf-8").split())

    assert f"`{status}`, code `{code}`" in text or f"`{status} {code}`" in text
    assert f'"{message}"' in text


# ---------------------------------------------------- the page's program for an engine key (#3541)


def _engine_key_program() -> str:
    """The program the page gives for an operator's key, as a person pastes it."""
    section = _ROTATION.read_text(encoding="utf-8").partition("## Operator keys on TensorFold")[2]
    return re.search(r"python3 - LABEL new <<'PY'\n(.*?\n)PY\n", section, re.S).group(1)


def _keys_the_engine_reads(text: str) -> list[tuple[str, str]]:
    """TensorFold 0.6.6's reading of the file: a ``#`` line is nothing, any other is a key."""
    lines = [line.strip() for line in text.splitlines()]
    return [
        (label.strip(), key.strip())
        for label, _, key in (li.partition(":") for li in lines if li and not li.startswith("#"))
    ]


def _run_on(tmp_path: Path, held: str, label: str, do: str = "new"):
    """The page's program run beside a key file holding ``held``: the file, its inode before, the run."""
    keys = tmp_path / "secrets" / "tensorfold_api_key.txt"
    keys.parent.mkdir()
    keys.write_text(held)
    keys.chmod(0o600)
    inode = keys.stat().st_ino
    ran = subprocess.run(
        [sys.executable, "-", label, do],
        input=_engine_key_program(),
        cwd=tmp_path,
        text=True,
        capture_output=True,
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
    keys, inode, ran = _run_on(tmp_path, held, "guest")

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    assert keys.stat().st_ino == inode
    assert oct(keys.stat().st_mode & 0o777) == "0o600"
    read = _keys_the_engine_reads(keys.read_text())
    assert read[:2] == [("squadops", "the-deploys"), ("other", "kept")]
    [(label, written)] = read[2:]
    assert label == "guest"
    assert len(written) >= 43 and written not in held


@pytest.mark.parametrize("line", ["guest: withdrawn", " \tguest: withdrawn", "#\tguest: withdrawn"])
def test_the_pages_program_removes_a_key_however_its_line_stands(tmp_path, line):
    """Bug caught: a key taken away while a counted Campaign has its line switched off left in the
    file, where the runtime switches it on again at the Campaign's end (SIP-0109 §24fv)."""
    held = f"squadops: the-deploys\n{line}\n# guest: a note\nother: kept\n"

    keys, inode, ran = _run_on(tmp_path, held, "guest", "remove")

    assert ran.returncode == 0
    assert keys.stat().st_ino == inode
    assert _keys_the_engine_reads(keys.read_text()) == [
        ("squadops", "the-deploys"),
        ("other", "kept"),
    ]
    assert "withdrawn" not in keys.read_text() and "# guest: a note" in keys.read_text()


def test_the_line_the_pages_program_writes_is_one_the_runtime_can_switch(tmp_path):
    """The page and the adapter agree on the line's form, and ``keep`` changes the form alone. Bug
    caught: a counted Campaign that can never have the engine, though the page was followed."""
    from adapters.llm.engine_clients import TensorFoldClients

    held = "squadops: the-deploys\nguest: its-own\n"
    keys, _, ran = _run_on(tmp_path, held, "guest", "keep")

    assert ran.returncode == 0
    read = _keys_the_engine_reads(keys.read_text())
    assert read == [("squadops", "the-deploys"), ("guest", "its-own")]
    clients = asyncio.run(TensorFoldClients("http://e", "the-deploys", keys).clients())
    assert [(c.label, c.own, c.switchable) for c in clients] == [
        ("squadops", True, False),
        ("guest", False, True),
    ]


@pytest.mark.parametrize(
    ("label", "do", "why"),
    [
        ("guest", "keep", "no line with that label"),
        ("guest", "remove", "no line"),
        ("a", "x", "new,"),
    ],
)
def test_the_pages_program_refuses_what_it_cant_do_before_it_writes(tmp_path, label, do, why):
    held = "squadops: the-deploys\nother: kept\n"
    keys, _, ran = _run_on(tmp_path, held, label, do)
    assert ran.returncode != 0 and why in ran.stderr
    assert keys.read_text() == held


@pytest.mark.parametrize("label", ["squadops", "", "two words", "a:b", "x" * 65, "guest\n"])
def test_the_pages_program_refuses_a_label_before_it_writes(tmp_path, label):
    """Bug caught: a label TensorFold can't read makes the whole file unreadable to it, and it
    then refuses every client, the deploy's own included. And ``squadops`` is the deploy's line."""
    held = "squadops: the-deploys\nother: kept\n"

    keys, _, ran = _run_on(tmp_path, held, label)

    assert ran.returncode != 0
    assert "not a label to write" in ran.stderr
    assert keys.read_text() == held
