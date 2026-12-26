"""Every credential a deploy holds, or a refusal (#3547 and #3536, their review of 2026-12-26).

What bug would these catch? A list that lacks a credential and doesn't say so. Then the credential is
published, by a scan that reads "clean".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from squadops.bootstrap.setup.credential_inventory import (
    InventoryUnreadable,
    read_inventory,
)

REGISTRY = {
    "credentials": [
        {"env": "DB_PASSWORD", "secret_file": "secrets/db.txt", "committed": ["first-pw"]},
        {
            "env": "ENGINE_API_KEY",
            "secret_file": "secrets/keys.txt",
            "secret_format": "squadops: {value}",
            "secret_key_label": "squadops",
        },
        {"env": "ADMIN", "secret_file": None},
    ]
}
ENV = "DB_PASSWORD=pw-0123\nENGINE_API_KEY=k-squad\nADMIN=orchardist\nMODEL=a-model\n"
KEYS = "squadops: k-squad\nguest:k-guest\n#\toff: k-off\n"
CONTAINERS = {"squadops-api": [("PATH", "/bin"), ("LOG_LEVEL", "info")]}


@pytest.fixture
def deploy(tmp_path) -> Path:
    (tmp_path / "infra").mkdir()
    (tmp_path / "secrets").mkdir()
    (tmp_path / "infra/deploy_credentials.json").write_text(json.dumps(REGISTRY))
    (tmp_path / ".env").write_text(ENV)
    (tmp_path / "secrets/db.txt").write_text("pw-0123\n")
    (tmp_path / "secrets/keys.txt").write_text(KEYS)
    return tmp_path


def _held(deploy, containers=CONTAINERS) -> list[tuple[str, str, str]]:
    return [(c.where, c.what, c.value) for c in read_inventory(deploy, containers).credentials]


def test_each_place_gives_what_it_holds(deploy):
    """Bugs caught: the engine's other clients' keys unknown, one switched off most of all; a name
    that doesn't say secret, though the registry does; and a setting taken for a credential."""
    assert _held(deploy) == [
        (".env", "DB_PASSWORD", "pw-0123"),
        (".env", "ENGINE_API_KEY", "k-squad"),
        (".env", "ADMIN", "orchardist"),
        ("secrets/db.txt", "", "pw-0123"),
        ("secrets/keys.txt", "line 1", "k-squad"),
        ("secrets/keys.txt", "line 2", "k-guest"),
        ("secrets/keys.txt", "line 3", "k-off"),
    ]


@pytest.mark.parametrize(
    ("pair", "found"),
    [
        (("OLD_TOKEN", "still-running"), [("OLD_TOKEN", "still-running")]),
        (("STORE", "pg://u:p%2Fw@db/x"), [("STORE, the password in it", v) for v in ("p/w", "p%2Fw")]),
        (("API_TOKEN", "secret://db"), []),
        (("QUEUE_URL", "amqp://us:secret://queue@queue:5672/"), []),
        (("API_TOKEN", ""), []),
        (("SQUADOPS__SECRETS__PROVIDER", "docker_secret"), []),
    ],
    ids=["a-value-env-no-longer-has", "in-an-address", "a-reference", "a-reference-in-an-address", "empty", "a-setting"],
)  # fmt: skip
def test_a_containers_own_credentials_are_the_deploys_too(deploy, pair, found):
    got = _held(deploy, {"squadops-api": [pair]})
    assert [(what, value) for where, what, value in got if where == "squadops-api"] == found


@pytest.mark.parametrize(
    ("line", "values"),
    [
        ("X_TOKEN='a b#c' # note", ["a b#c"]),
        ('export X_TOKEN="ab"', ["ab"]),
        ("X_TOKEN=ab#c # note", ["ab#c"]),
        ("X_TOKEN=one\nX_TOKEN=two", ["one", "two"]),
    ],
    ids=["quoted", "exported", "a-note-after-it", "set-twice"],
)
def test_a_value_is_what_compose_makes_of_the_line(deploy, line, values):
    """Bug caught: the quotes or the note kept as part of the value, which is then found nowhere."""
    (deploy / ".env").write_text(f"{ENV}{line}\n")
    assert [value for _, what, value in _held(deploy) if what == "X_TOKEN"] == values


def test_a_public_default_is_known_as_one_wherever_it_is(deploy):
    (deploy / ".env").write_text(ENV.replace("pw-0123", "first-pw"))
    held = read_inventory(deploy, {"squadops-db": [("PASSWORD", "first-pw")]}).credentials
    assert [c.where for c in held if c.default] == [".env", "squadops-db"]


def test_a_credential_the_deploy_doesnt_set_is_named_and_its_file_isnt_asked_for(deploy):
    """The registry gains a credential with a pull, and ``.env`` gains it with the next deploy."""
    (deploy / ".env").write_text("ENGINE_API_KEY=k-squad\nADMIN=\n")
    (deploy / "secrets/db.txt").unlink()
    assert read_inventory(deploy, CONTAINERS).unset == ("ADMIN", "DB_PASSWORD")


def _absent(name):
    return lambda deploy: (deploy / name).unlink()


def _holds(name, content):
    return lambda deploy: (deploy / name).write_bytes(content)


def _locked(name):
    return lambda deploy: (deploy / name).chmod(0)


def _a_folder(deploy):
    (deploy / ".env").unlink()
    (deploy / ".env").mkdir()


def _a_locked_folder(deploy):
    (deploy / "secrets/more").mkdir(mode=0)


@pytest.mark.parametrize(
    ("done", "says"),
    [
        (_absent(".env"), ".env isn't there"),
        (_a_folder, ".env isn't there, or isn't a file"),
        (_locked(".env"), ".env can't be read (PermissionError)"),
        (_holds(".env", b"DB_PASSWORD=\xff\xfe\n"), ".env can't be read (UnicodeDecodeError)"),
        (_holds(".env", b""), ".env sets none of the credentials"),
        (_holds(".env", b"DB_PASSWORD=pw-0123\npw-4567\n"), ".env, line 2, isn't NAME=value"),
        (_holds(".env", b'DB_PASSWORD="pw-0123\n'), ".env, line 1, has quotes"),
        (_holds(".env", b'DB_PASSWORD="pw\\"0123"\n'), ".env, line 1, has quotes"),
        (_holds(".env", b'DB_PASSWORD="pw\\n0123"\n'), ".env, line 1, has quotes"),
        (_absent("infra/deploy_credentials.json"), "deploy_credentials.json isn't there"),
        (_holds("infra/deploy_credentials.json", b"{"), "doesn't name the deploy's credentials"),
        (_holds("infra/deploy_credentials.json", b'{"credentials": []}'), "doesn't name the"),
        (_absent("secrets/db.txt"), "secrets/db.txt, which is made from DB_PASSWORD, isn't there"),
        (_absent("secrets/keys.txt"), "which is made from ENGINE_API_KEY, isn't there"),
        (_holds("secrets/db.txt", b"\n"), "secrets/db.txt is empty"),
        (_locked("secrets/db.txt"), "secrets/db.txt can't be read (PermissionError)"),
        (_a_locked_folder, "secrets/ can't be read whole (PermissionError)"),
        (_holds("secrets/keys.txt", b"squadops: k-squad\nk one\n"), "keys.txt: line 2 is neither"),
        (_holds("secrets/keys.txt", b"# was k-1112223334445556 once\n"), "keys.txt: line 1 is a comment"),
        (_holds("secrets/other.txt", b"pw-1\npw-2\n"), "secrets/other.txt holds several lines"),
    ],
)  # fmt: skip
def test_a_list_that_may_lack_one_isnt_given(deploy, done, says):
    """Bug caught: any of these read as a deploy with fewer credentials. A missing ``.env`` gave an
    empty list, and the scan passed a file with the database's password in it."""
    done(deploy)
    with pytest.raises(InventoryUnreadable) as refused:
        read_inventory(deploy, CONTAINERS)
    assert says in str(refused.value)
    assert not [v for v in ("pw-", "k-1", "k-s") if v in str(refused.value)]


def test_no_containers_read_is_no_deploy_without_containers(deploy):
    with pytest.raises(InventoryUnreadable, match="none of the deploy's containers"):
        read_inventory(deploy, {})


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("pw-9", ["pw-9"]),
        ("guest:pw-9", ["guest:pw-9", "pw-9"]),
        ("-----BEGIN KEY-----\nQUJD\n-----END KEY-----",) * 2,
    ],
    ids=["one-value", "a-label-and-a-value", "a-private-key"],
)
def test_a_file_the_registry_doesnt_name_is_a_credential_whole(deploy, text, values):
    (deploy / "secrets/more").mkdir()
    (deploy / "secrets/more/theirs").write_text(f"{text}\n")
    got = [v for where, _, v in _held(deploy) if where == "secrets/more/theirs"]
    assert got == (values if isinstance(values, list) else [values])


def test_a_credential_isnt_in_what_the_objects_print(deploy):
    assert "pw-0123" not in repr(read_inventory(deploy, CONTAINERS))
