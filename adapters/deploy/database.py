"""The deploy's database, worked on from inside its own container (SIP-0119 §3.5, §3.7).

Everything here is done as the recovery role, a superuser with no password. The network refuses a
role with no password, so it is reached only through the database container's own socket. The writers'
role, ``squadops``, is what the fence shuts out.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path

from adapters.deploy.containers import DATABASE_CONTAINER, Containers
from adapters.deploy.shell import Shell
from squadops.deploy.models import Backup
from squadops.deploy.readings import HeldBy
from squadops.ports.deploy import DeployHostError

WRITERS = "squadops"
RECOVERY = "squadops_recovery"
IN_SERVICE = "squadops"
#: How this service's own sessions are told from anyone else's.
_OURS = "squadops-deployer"

_PROOF = "squadops_deploy_proof"
_RESTORING = "squadops_restoring"

#: §3.5, "Who can write to a restored database": each role that may log in, and whether it is a
#: superuser. A role that isn't here, or that has become one, refuses the step.
LISTED_ROLES: Mapping[str, bool] = {
    WRITERS: True,
    RECOVERY: True,
    "keycloak": False,
    "langfuse": False,
    "squadops_test": False,
}
#: What lets a connection in: the image's own rules. The network asks for a password.
LISTED_RULES = frozenset(
    {
        "local all all trust",
        "host all all 127.0.0.1 trust",
        "host all all ::1 trust",
        "local replication all trust",
        "host replication all 127.0.0.1 trust",
        "host replication all ::1 trust",
        "host all all all scram-sha-256",
    }
)
LISTED_EXTENSIONS = frozenset({"plpgsql", "pg_trgm"})

_UNLISTED = f"""
select 'role ' || rolname || case when rolsuper then ' is a superuser' else ' can log in' end
  from pg_roles where (rolcanlogin or rolsuper or rolreplication) and rolname !~ '^pg_'
   and not exists (select from (values {", ".join(f"('{r}', {s})" for r, s in LISTED_ROLES.items())})
                     as listed (name, super) where name = rolname and super = rolsuper)
union all
select 'role ' || pg_get_userbyid(member) || ' is a member of ' || pg_get_userbyid(roleid)
  from pg_auth_members where pg_get_userbyid(member) !~ '^pg_'
union all
select 'subscription ' || subname from pg_subscription
union all
select 'prepared transaction ' || gid from pg_prepared_xacts
union all
select 'server library ' || setting from pg_settings
 where name in ('shared_preload_libraries', 'session_preload_libraries', 'local_preload_libraries')
   and setting <> ''
"""
_RULES = """
select concat_ws(' ', type, array_to_string(database, ','), array_to_string(user_name, ','),
                 address, coalesce(auth_method, error))
  from pg_hba_file_rules
"""
ROWS_BY_TABLE = """
select coalesce(json_object_agg(relname, rows), '{}') from (
  select c.relname, (xpath('/row/n/text()', query_to_xml(
           format('select count(*) as n from %I.%I', n.nspname, c.relname), false, true, ''
         )))[1]::text::bigint as rows
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public' and c.relkind in ('r', 'p')) counted
"""


def scram_verifier(password: str, *, salt: bytes | None = None, iterations: int = 4096) -> str:
    """What the server keeps of a password (RFC 5803), made here so that the password itself is in
    no statement and no log."""
    salt = salt or os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    s, k, v = (base64.b64encode(x).decode() for x in (salt, stored, server))
    return f"SCRAM-SHA-256${iterations}:{s}${k}:{v}"


def _quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class Database:
    def __init__(
        self,
        shell: Shell,
        containers: Containers,
        *,
        backups: Path,
        container: str = DATABASE_CONTAINER,
    ) -> None:
        self._shell, self._containers = shell, containers
        self._backups, self.container = backups, container
        self._role_ready = False

    # Statements.

    def _psql(self, database: str, role: str) -> list[str]:
        return [
            *("docker", "exec", "-i", "-e", f"PGAPPNAME={_OURS}", self.container),
            *("psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-U", role, "-d", database),
        ]

    def _ask(self, sql: str, *, what: str, database: str = "postgres", timeout: float = 120) -> str:
        """Run statements as the recovery role. They go in on standard input."""
        self._ready()
        return self._shell.read(
            self._psql(database, RECOVERY), what=what, stdin=sql, timeout=timeout
        ).strip()

    def _ready(self) -> None:
        """The recovery role is made at the service's first use of the database, by the writers'
        role from inside the container, while that can still log in."""
        if self._role_ready:
            return
        exists = self._shell.run(
            self._psql("postgres", RECOVERY),
            what="reading the database",
            stdin="select 1",
            ok=(0, 2),
        )
        if exists.returncode:
            self._shell.read(
                self._psql("postgres", WRITERS),
                what="making the recovery role",
                stdin=f"create role {RECOVERY} login superuser",
            )
        self._role_ready = True

    # Reads.

    def applied_migrations(self) -> tuple[str, ...]:
        listed = self._ask(
            "select filename from _schema_migrations order by 1",
            what="reading the migrations",
            database=IN_SERVICE,
        )
        return tuple(listed.splitlines())

    def row_counts(self, database: str = IN_SERVICE) -> dict[str, int]:
        return json.loads(
            self._ask(ROWS_BY_TABLE, what="counting rows", database=database, timeout=600)
        )

    def held_by(self) -> HeldBy | None:
        lease = self._ask(
            "select json_build_array(holder, deploy_id, confirmed_at is not null) from box_lease",
            what="reading the box's lease",
            database=IN_SERVICE,
        )
        return HeldBy(*json.loads(lease)) if lease else None

    # The fence.

    def raise_fence(self) -> None:
        self._ask(f"alter role {WRITERS} nologin", what="raising the fence")

    def allow_login(self) -> None:
        self._ask(f"alter role {WRITERS} login", what="lowering the fence")

    def fence_is_up(self) -> bool:
        return self._ask(
            f"select rolcanlogin from pg_roles where rolname = '{WRITERS}'",
            what="reading the fence",
        ) == "f"  # fmt: skip

    def _sessions(self) -> list[dict]:
        """Every client's session on the database in service but this service's own."""
        listed = self._ask(
            f"""select coalesce(json_agg(json_build_object(
                    'pid', pid, 'role', usename, 'program', application_name,
                    'from', host(client_addr))), '[]')
                  from pg_stat_activity
                 where datname = '{IN_SERVICE}' and backend_type = 'client backend'
                   and not (usename = '{RECOVERY}' and application_name = '{_OURS}')""",
            what="reading the sessions",
        )
        return json.loads(listed)

    @staticmethod
    def _says(session: dict) -> str:
        came = session["from"] or "inside the container"
        return f"{session['role']} from {came}: {session['program'] or 'unnamed'}"

    def sessions(self) -> tuple[str, ...]:
        return tuple(self._says(s) for s in self._sessions())

    def strangers(self) -> tuple[str, ...]:
        ours = self._containers.addresses()
        return tuple(self._says(s) for s in self._sessions() if s["from"] not in ours)

    def unlisted_writers(self) -> tuple[str, ...]:
        found = self._ask(_UNLISTED, what="reading who can write").splitlines()
        rules = self._ask(_RULES, what="reading who may connect").splitlines()
        found += [f"connection rule: {r}" for r in rules if r not in LISTED_RULES]
        extensions = self._ask(
            "select extname from pg_extension",
            what="reading the extensions",
            database=IN_SERVICE,
        ).splitlines()
        found += [f"extension {e}" for e in extensions if e not in LISTED_EXTENSIONS]
        return tuple(sorted(found))

    def set_password(self, password: str) -> None:
        if not self.fence_is_up():
            raise DeployHostError("the writers' role can log in, so it is given no new password")
        self._ask(
            f"alter role {WRITERS} password {_quoted(scram_verifier(password))}",
            what="setting the new password",
        )

    # The box's lease, written in the database itself (§3.5, "with the runtime down").

    def write_hold(self, record_id: str, *, overdue_at: datetime, reason: str) -> None:
        self._ask(
            f"""insert into box_lease (box_id, holder, held_by, campaign_id, acquired_at,
                                       expires_at, deploy_id, overdue_at, confirmed_at)
                values ('box', 'deploy', {_quoted(_OURS)}, null, now(), null,
                        {_quoted(record_id)}, {_quoted(overdue_at.isoformat())}, now())
                on conflict (box_id) do update set
                    holder = excluded.holder, held_by = excluded.held_by, campaign_id = null,
                    acquired_at = excluded.acquired_at, expires_at = null,
                    deploy_id = excluded.deploy_id, overdue_at = excluded.overdue_at,
                    confirmed_at = excluded.confirmed_at""",
            what="writing the deploy's hold",
            database=IN_SERVICE,
        )

    # Backups.

    def _file(self, name: str) -> Path:
        if Path(name).name != name:
            raise DeployHostError("a backup's name is a file's name, with no path")
        return self._backups / name

    def take_backup(self, record_id: str, *, nothing_writing: bool) -> Backup:
        """Dump, restore into a scratch database, and compare every table's rows.

        The rows are counted in the very snapshot that is dumped, held open for it. So the two are
        equal whatever is written meanwhile, and one row's difference is a copy that isn't whole."""
        self._ready()
        self._backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        taken_at = datetime.now(UTC)
        name = f"{record_id}-{taken_at:%Y%m%dT%H%M%SZ}.dump"
        path = self._file(name)
        holder = subprocess.Popen(
            self._psql(IN_SERVICE, RECOVERY),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=self._shell.environment(),
            text=True,
        )
        assert holder.stdin is not None and holder.stdout is not None
        try:
            holder.stdin.write(
                "begin transaction isolation level repeatable read read only;\n"
                "select pg_export_snapshot();\n"
            )
            holder.stdin.flush()
            snapshot = holder.stdout.readline().strip()
            if not snapshot:
                raise DeployHostError("the database gave no snapshot to dump")
            holder.stdin.write(" ".join(ROWS_BY_TABLE.split()) + ";\n")
            holder.stdin.flush()
            rows = json.loads(holder.stdout.readline() or "null")
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out:
                self._shell.run(
                    [
                        *("docker", "exec", self.container, "pg_dump", "-U", RECOVERY),
                        *("-d", IN_SERVICE, "-Fc", "--no-owner", f"--snapshot={snapshot}"),
                    ],
                    what="dumping the database",
                    into=out,
                    timeout=None,
                )
                os.fsync(out.fileno())
        finally:
            holder.stdin.close()
            holder.wait(timeout=30)
        try:
            self._restore_into(_PROOF, path)
            restored = self.row_counts(_PROOF)
        finally:
            self._ask(f"drop database if exists {_PROOF}", what="removing the proof's database")
        if restored != rows or not rows:
            path.unlink()
            raise DeployHostError("the backup's restore doesn't hold the rows that were dumped")
        return Backup(name, taken_at, self._digest(path), rows, nothing_writing)

    @staticmethod
    def _digest(path: Path) -> str:
        with open(path, "rb") as held:
            return hashlib.file_digest(held, "sha256").hexdigest()

    def path_of(self, backup: Backup) -> Path:
        return self._file(backup.name)

    def has_backup(self, backup: Backup) -> bool:
        path = self._file(backup.name)
        return path.is_file() and self._digest(path) == backup.sha256

    def forget_backups(self, keep: Collection[str]) -> None:
        for path in self._backups.glob("*.dump"):
            if path.name not in keep:
                path.unlink()

    # Restoring.

    def exists(self, database: str) -> bool:
        asked = f"select count(*) from pg_database where datname = {_quoted(database)}"
        return self._ask(asked, what="reading the server's databases") == "1"

    def _restore_into(self, database: str, dump: Path) -> None:
        """A new database lets every role connect (§3.5). So this one is made closed, the right to
        connect is taken from everyone but its owner, and only then is it opened and filled."""
        for statement in (
            f"drop database if exists {database}",
            f"create database {database} owner {WRITERS} allow_connections false",
            f"revoke all on database {database} from public",
            f"alter database {database} allow_connections true",
        ):
            self._ask(statement, what=f"making {database}")
        with open(dump, "rb") as source:
            done = self._shell.run(
                [
                    *("docker", "exec", "-i", "-e", f"PGAPPNAME={_OURS}", self.container),
                    *("pg_restore", "-U", RECOVERY, "-d", database),
                    *("--no-owner", f"--role={WRITERS}", "--exit-on-error"),
                ],
                what="restoring the backup",
                source=source,
                timeout=None,
            )
        if done.stderr.strip():
            raise DeployHostError(f"restoring the backup: {self._shell.last_line(done.stderr)}")

    def restore(self, backup: Backup, *, kept_as: str) -> None:
        if not self.has_backup(backup):
            raise DeployHostError("the backup's file isn't the one that was proven")
        self._restore_into(_RESTORING, self._file(backup.name))
        if self.row_counts(_RESTORING) != dict(backup.rows):
            raise DeployHostError("the restored database doesn't hold the backup's rows")
        # Both names change together, or neither does.
        self._ask(
            f"begin; alter database {IN_SERVICE} rename to {kept_as};"
            f" alter database {_RESTORING} rename to {IN_SERVICE}; commit;",
            what="putting the restored database in service",
        )


def new_password() -> str:
    """Letters and digits, since it is part of an address."""
    return secrets.token_hex(24)
