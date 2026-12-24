#!/usr/bin/env python3
"""Re-sync the realm exports into Keycloak realms that already exist (#372).

Keycloak's ``--import-realm`` imports a realm only when it does not exist yet; every
later change to ``infra/auth/squadops-realm*.json`` — a new client, a role, a mapper —
silently never reaches an environment whose realm is already in the Keycloak DB (#326's
``squadops-agent`` client was the first casualty). This runs after Keycloak is healthy in
the deploy: for every export the compose mounts, if its realm exists, ``partialImport``
the export with ``ifResourceExists=SKIP`` — idempotent and non-destructive (adds what is
missing, leaves existing resources and users alone).

#2083: then each confidential client's service account is given the realm roles the export
declares on its user, which ``partialImport`` (users omitted) never carries.

#2006: then each confidential client's secret is set from ``.env`` (the registry,
``infra/deploy_credentials.json``, names which variable holds which client's). The exports carry
a seed value, which every deploy used to keep; now a realm the export created is brought to the
deploy's own secret the first time this runs, and a rotation is ``.env`` plus a deploy.

#2079: then each realm user's password is set from ``.env`` the same way, unless the user already
signs in with it. The exports commit no password for it, so a realm an export creates gets the
deploy's own value on its first sync.

#2464: before that, a realm user the registry names and the export declares, which a realm created
before the declaration lacks, is created from it with the realm roles it declares. Additive only: an
existing user is never changed, and a user the registry doesn't name is a dev seed, left to
``--import-realm``.

#3525: then each realm role the export declares is brought to the export's description.
``partialImport`` skips a role that exists, so a corrected description never reached a realm made
before the correction, and the console went on showing the old one. Only the description is
written, on a role the export names.

#3770: ``--replace-admin-password`` changes the administrator's own password and does nothing else. It
reads the one Keycloak has on its input and sets the deploy's. The rotation used Keycloak's
``kcadm.sh``: with a password piped to it, it can stop reading when its input ends, and then it waits
forever (17 of 40 sign-ins on 24.0.5).

It ends 1 when Keycloak refused or lacked anything it was asked for, and each such line says so.

stdlib only, so any deploy pipeline can call it. Usage:

    keycloak_realm_sync.py [--base-url http://localhost:8180] [--admin admin]
                           [--password-file secrets/keycloak_admin_password.txt] EXPORT...
    keycloak_realm_sync.py --replace-admin-password < the password it has now
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_credentials import REPO, load_registry, read_env  # noqa: E402

#: What a partial import carries. Users are deliberately absent: a realm export's users
#: are dev seeds, and re-importing them would be the one destructive thing this can do.
PARTIAL_IMPORT_SECTIONS = ("clients", "roles", "groups", "identityProviders", "clientScopes")


class Refused(str):
    """A line that says what Keycloak refused or lacked. It is printed like any other, and the run
    ends 1 for it. Until 2026-12-24 it ended 0, so a deploy read as synced and a rotation as done
    with a client's old secret still in the realm."""


def partial_import_payload(export: dict) -> dict:
    """The body ``POST /admin/realms/{realm}/partialImport`` takes, from a realm export."""
    payload: dict = {"ifResourceExists": "SKIP"}
    for section in PARTIAL_IMPORT_SECTIONS:
        if export.get(section):
            payload[section] = export[section]
    return payload


def admin_token(base_url: str, admin: str, password: str) -> str:
    body = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": admin,
            "password": password,
        }
    ).encode()
    req = urllib.request.Request(
        f"{base_url}/realms/master/protocol/openid-connect/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)["access_token"]


#: #2426: how long the admin-token request is retried. A deploy that recreates Postgres under a
#: running Keycloak leaves dead connections in Keycloak's pool, and a request that draws one is
#: answered 400 until the pool discards them: 14 s on the MacBook's 2026-10-18 deploy, whose sync
#: failed once and was read as a warning.
TOKEN_RETRY_SECONDS = 60
_TOKEN_RETRY_PAUSE_SECONDS = 3
_clock = time.monotonic
_sleep = time.sleep


def admin_token_when_ready(base_url: str, admin: str, password: str) -> str:
    """``admin_token``, retried for ``TOKEN_RETRY_SECONDS`` while Keycloak answers 400 or 5xx or
    refuses the connection (#2426). Any other answer, such as 401 for a wrong password, raises at
    once: waiting does not change it."""
    give_up = _clock() + TOKEN_RETRY_SECONDS
    while True:
        try:
            return admin_token(base_url, admin, password)
        except urllib.error.HTTPError as exc:
            if (exc.code != 400 and exc.code < 500) or _clock() >= give_up:
                raise
            why = f"answered {exc.code}"
        except urllib.error.URLError as exc:
            if _clock() >= give_up:
                raise
            why = f"unreachable ({exc.reason})"
        print(f"keycloak_realm_sync: admin token {why}; retrying", file=sys.stderr)
        _sleep(_TOKEN_RETRY_PAUSE_SECONDS)


def _request(base_url: str, token: str, method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        return exc.code, None


def sync_export(base_url: str, token: str, export_path: Path) -> str:
    """One export: skip a realm Keycloak does not have (``--import-realm`` owns first
    creation), else partial-import and report what was added / skipped."""
    export = json.loads(export_path.read_text())
    realm = export["realm"]
    status, _ = _request(base_url, token, "GET", f"/admin/realms/{realm}")
    if status == 404:
        return f"{export_path.name}: realm {realm!r} does not exist yet — left to --import-realm"
    if status != 200:
        return Refused(f"{export_path.name}: realm {realm!r} lookup returned {status}")
    status, result = _request(
        base_url,
        token,
        "POST",
        f"/admin/realms/{realm}/partialImport",
        partial_import_payload(export),
    )
    if status != 200 or not isinstance(result, dict):
        return Refused(f"{export_path.name}: partialImport of {realm!r} returned {status}")
    return (
        f"{export_path.name}: realm {realm!r} synced — added {result.get('added', 0)}, "
        f"skipped {result.get('skipped', 0)}, overwritten {result.get('overwritten', 0)}"
    )


def declared_role_descriptions(export: dict) -> dict[str, str]:
    """Each realm role the export declares with a description, by name (#3525)."""
    return {
        r["name"]: r["description"]
        for r in (export.get("roles") or {}).get("realm") or ()
        if r.get("name") and r.get("description")
    }


def set_role_description(base_url: str, token: str, realm: str, name: str, description: str) -> str:
    """Bring a live realm role's description to the export's (#3525).

    The role is read whole and written back with only its description changed, so its
    composites and attributes stay as the realm holds them. A role the realm lacks is left:
    ``partialImport`` adds it, description included, and a role that still isn't there is
    reported and not created here."""
    path = f"/admin/realms/{realm}/roles/{urllib.parse.quote(name, safe='')}"
    status, role = _request(base_url, token, "GET", path)
    if status != 200 or not isinstance(role, dict):
        return Refused(f"{realm}/{name}: realm role not found ({status})")
    if role.get("description") == description:
        return f"{realm}/{name}: description already the export's"
    status, _ = _request(base_url, token, "PUT", path, {**role, "description": description})
    if status not in (200, 204):
        return Refused(f"{realm}/{name}: setting its description returned {status}")
    return f"{realm}/{name}: description brought to the export's"


def declared_service_account_roles(export: dict) -> dict[str, list[str]]:
    """Each confidential client's service-account realm roles, as the export declares them on the
    ``service-account-<client>`` user, by clientId (#2083)."""
    return {
        u["serviceAccountClientId"]: list(u.get("realmRoles") or ())
        for u in export.get("users") or ()
        if u.get("serviceAccountClientId") and u.get("realmRoles")
    }


def grant_service_account_roles(
    base_url: str, token: str, realm: str, client_id: str, roles: list[str]
) -> str:
    """Add the export's declared realm roles to a client's live service-account user (#2083).

    ``partialImport`` leaves users out, and a service account's roles live on its user, so a
    client added to an export after its realm was created arrives without them. Additive: a role
    already held is left, nothing is removed, and no human user is touched."""
    query = urllib.parse.urlencode({"clientId": client_id})
    status, found = _request(base_url, token, "GET", f"/admin/realms/{realm}/clients?{query}")
    if status != 200 or not found:
        return Refused(f"{realm}/{client_id}: client not found ({status})")
    status, user = _request(
        base_url,
        token,
        "GET",
        f"/admin/realms/{realm}/clients/{found[0]['id']}/service-account-user",
    )
    if status != 200 or not user:
        return Refused(f"{realm}/{client_id}: no service-account user ({status})")
    mappings = f"/admin/realms/{realm}/users/{user['id']}/role-mappings/realm"
    status, held = _request(base_url, token, "GET", mappings)
    if status != 200:
        return Refused(f"{realm}/{client_id}: reading its roles returned {status}")
    missing = sorted(set(roles) - {r["name"] for r in held or ()})
    if not missing:
        return f"{realm}/{client_id}: service account already holds {sorted(roles)}"
    representations = []
    for name in missing:
        status, role = _request(base_url, token, "GET", f"/admin/realms/{realm}/roles/{name}")
        if status != 200 or not role:
            return Refused(f"{realm}/{client_id}: realm role {name!r} not found ({status})")
        representations.append(role)
    status, _ = _request(base_url, token, "POST", mappings, representations)
    if status not in (200, 204):
        return Refused(f"{realm}/{client_id}: adding {missing} returned {status}")
    return f"{realm}/{client_id}: service account granted {missing}"


def client_secrets(registry: list[dict], env: dict[str, str]) -> dict[str, str]:
    """Each Keycloak client's secret as ``.env`` holds it, by clientId (#2006)."""
    return {
        c["keycloak_client"]: env[c["env"]]
        for c in registry
        if c.get("keycloak_client") and env.get(c["env"])
    }


def set_client_secret(base_url: str, token: str, realm: str, client_id: str, secret: str) -> str:
    """Bring one client's secret to ``secret``; a client already holding it is left alone."""
    query = urllib.parse.urlencode({"clientId": client_id})
    status, found = _request(base_url, token, "GET", f"/admin/realms/{realm}/clients?{query}")
    if status != 200 or not found:
        return Refused(f"{realm}/{client_id}: not found ({status})")
    client = found[0]
    path = f"/admin/realms/{realm}/clients/{client['id']}"
    status, current = _request(base_url, token, "GET", f"{path}/client-secret")
    if status == 200 and (current or {}).get("value") == secret:
        return f"{realm}/{client_id}: secret already the deploy's"
    status, _ = _request(base_url, token, "PUT", path, {**client, "secret": secret})
    if status not in (200, 204):
        return Refused(f"{realm}/{client_id}: setting the secret returned {status}")
    return f"{realm}/{client_id}: secret set from .env"


def user_passwords(registry: list[dict], env: dict[str, str]) -> dict[str, str]:
    """Each realm user's password as ``.env`` holds it, by username (#2079)."""
    return {
        c["keycloak_user"]: env[c["env"]]
        for c in registry
        if c.get("keycloak_user") and env.get(c["env"])
    }


def declared_users(export: dict, usernames: set[str]) -> dict[str, dict]:
    """The export's declaration of each realm user the registry names, by username (#2464). A
    service account is never one: its user belongs to its client."""
    return {
        u["username"]: u
        for u in export.get("users") or ()
        if u.get("username") in usernames and not u.get("serviceAccountClientId")
    }


#: What a created user carries from its declaration: never credentials, which the password step
#: sets from ``.env``, and never roles, which Keycloak takes only as role mappings.
_USER_FIELDS = ("username", "email", "emailVerified", "enabled", "firstName", "lastName")


def create_missing_user(base_url: str, token: str, realm: str, declared: dict) -> str:
    """Create a declared user that ``realm`` lacks, with the realm roles its export declares
    (#2464). A user who exists is left exactly as they are: a person's roles change only on
    purpose, never by a deploy."""
    username = declared["username"]
    query = urllib.parse.urlencode({"username": username, "exact": "true"})
    users = f"/admin/realms/{realm}/users"
    status, found = _request(base_url, token, "GET", f"{users}?{query}")
    if status != 200:
        return Refused(f"{realm}/{username}: looking the user up returned {status}")
    if found:
        return f"{realm}/{username}: user exists, left as it is"
    roles = []
    for name in declared.get("realmRoles") or ():
        status, role = _request(base_url, token, "GET", f"/admin/realms/{realm}/roles/{name}")
        if status != 200 or not role:
            return Refused(
                f"{realm}/{username}: realm role {name!r} not found ({status}); nothing created"
            )
        roles.append(role)
    body = {k: declared[k] for k in _USER_FIELDS if k in declared}
    status, _ = _request(base_url, token, "POST", users, body)
    if status not in (201, 204):
        return Refused(f"{realm}/{username}: creating the user returned {status}")
    status, found = _request(base_url, token, "GET", f"{users}?{query}")
    if status != 200 or not found:
        return Refused(f"{realm}/{username}: created, then not found ({status})")
    if roles:
        mappings = f"{users}/{found[0]['id']}/role-mappings/realm"
        status, _ = _request(base_url, token, "POST", mappings, roles)
        if status not in (200, 204):
            return Refused(f"{realm}/{username}: created, and granting its roles returned {status}")
    return f"{realm}/{username}: user created with {sorted(r['name'] for r in roles)}"


#: The realm's public client that takes a password grant: the CLI's (``squadops login``).
PASSWORD_GRANT_CLIENT = "squadops-cli"


def holds_password(base_url: str, realm: str, username: str, password: str) -> bool:
    """Whether ``username`` already signs in to ``realm`` with ``password`` (the CLI's own grant)."""
    body = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": PASSWORD_GRANT_CLIENT,
            "username": username,
            "password": password,
        }
    ).encode()
    req = urllib.request.Request(
        f"{base_url}/realms/{realm}/protocol/openid-connect/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except urllib.error.URLError:
        return False


def set_user_password(base_url: str, token: str, realm: str, username: str, password: str) -> str:
    """Bring one realm user's password to ``password`` (#2079); a user already holding it is left
    alone. The realm exports commit none, so a realm created from one gets the deploy's here."""
    if holds_password(base_url, realm, username, password):
        return f"{realm}/{username}: password already the deploy's"
    return _reset_password(base_url, token, realm, username, password)


def _reset_password(base_url: str, token: str, realm: str, username: str, password: str) -> str:
    query = urllib.parse.urlencode({"username": username, "exact": "true"})
    status, found = _request(base_url, token, "GET", f"/admin/realms/{realm}/users?{query}")
    if status != 200 or not found:
        return Refused(f"{realm}/{username}: user not found ({status})")
    status, _ = _request(
        base_url,
        token,
        "PUT",
        f"/admin/realms/{realm}/users/{found[0]['id']}/reset-password",
        {"type": "password", "value": password, "temporary": False},
    )
    if status not in (200, 204):
        return Refused(f"{realm}/{username}: setting the password returned {status}")
    return f"{realm}/{username}: password set from .env"


def replace_admin_password(base_url: str, admin: str, present: str, password: str) -> str:
    """Bring Keycloak's administrator from the ``present`` password to the deploy's (#3770), and sign
    in with it. One that already has the deploy's is left alone, so this can be run again."""
    try:
        admin_token_when_ready(base_url, admin, password)
        return f"master/{admin}: password already the deploy's"
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise
    try:
        token = admin_token_when_ready(base_url, admin, present)
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise
        return Refused(
            f"master/{admin}: neither the deploy's password nor the one on the input signs in"
        )
    line = _reset_password(base_url, token, "master", admin, password)
    if not isinstance(line, Refused):
        admin_token_when_ready(base_url, admin, password)
    return line


def sync_steps(base_url: str, token: str, export: Path) -> Iterator[str]:
    """One export's sync: a line for each step, as it is taken."""
    yield sync_export(base_url, token, export)
    document = json.loads(export.read_text())
    realm = document["realm"]
    status, _ = _request(base_url, token, "GET", f"/admin/realms/{realm}")
    if status != 200:
        return
    registry, env = load_registry(), read_env(REPO / ".env")
    # #3525: a role that already existed keeps its old description through partialImport.
    for name, description in sorted(declared_role_descriptions(document).items()):
        yield set_role_description(base_url, token, realm, name, description)
    # #2083: the service accounts' realm roles, which partialImport's users omission leaves out.
    for client_id, roles in sorted(declared_service_account_roles(document).items()):
        yield grant_service_account_roles(base_url, token, realm, client_id, roles)
    for client_id, secret in sorted(client_secrets(registry, env).items()):
        yield set_client_secret(base_url, token, realm, client_id, secret)
    # #2464: a user the export declares after its realm was created, before its password.
    passwords = user_passwords(registry, env)
    for _username, declared in sorted(declared_users(document, set(passwords)).items()):
        yield create_missing_user(base_url, token, realm, declared)
    for username, password in sorted(passwords.items()):
        yield set_user_password(base_url, token, realm, username, password)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("exports", nargs="*", type=Path)
    ap.add_argument(
        "--replace-admin-password",
        action="store_true",
        help="read the administrator's present password on the input and set the deploy's; no sync",
    )
    ap.add_argument(
        "--base-url", default=os.environ.get("KEYCLOAK_BASE_URL", "http://localhost:8180")
    )
    ap.add_argument("--admin", default=os.environ.get("KEYCLOAK_ADMIN", "admin"))
    ap.add_argument(
        "--password-file", type=Path, default=Path("secrets/keycloak_admin_password.txt")
    )
    args = ap.parse_args(argv)
    if bool(args.exports) == args.replace_admin_password:
        ap.error("name the exports to sync, or --replace-admin-password alone")
    password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD") or (
        args.password_file.read_text().strip() if args.password_file.exists() else ""
    )
    if not password:
        print(
            "keycloak_realm_sync: no admin password (KEYCLOAK_ADMIN_PASSWORD or --password-file)",
            file=sys.stderr,
        )
        return 2
    try:
        if args.replace_admin_password:
            present = sys.stdin.readline().strip()
            line = replace_admin_password(args.base_url, args.admin, present, password)
            print(line)
            return 1 if isinstance(line, Refused) else 0
        token = admin_token_when_ready(args.base_url, args.admin, password)
    except (urllib.error.URLError, KeyError, ValueError) as exc:
        print(f"keycloak_realm_sync: admin token failed: {exc}", file=sys.stderr)
        return 1
    refused = 0
    for export in args.exports:
        for line in sync_steps(args.base_url, token, export):
            print(line)
            refused += isinstance(line, Refused)
    if refused:
        print(
            f"keycloak_realm_sync: Keycloak refused or lacked {refused} of the above",
            file=sys.stderr,
        )
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
