"""The deploy's containers and images, through Docker Compose (SIP-0119 §3.5 to §3.7)."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from adapters.deploy.shell import Shell
from squadops.deploy.readings import FileReading, Service
from squadops.ports.deploy import DeployHostError

DATABASE_CONTAINER = "squadops-postgres"
QUEUE_CONTAINER = "squadops-rabbitmq"
ENGINE_CONTAINER = "squadops-tensorfold"

#: Compose runs it, and no deploy or rollback touches it: which engine serves is the operator's
#: (§3.5, "the engine and the models aren't the route's"). TensorFold isn't compose's at all.
_ENGINE = frozenset({"ollama"})

#: Every profile, since each compose call here has to know of whatever the deploy runs. One named here
#: would replace those that the deploy's own settings turn on (``COMPOSE_PROFILES``, #3892). Nothing is
#: started by its profile: ``start`` names each service.
_PROFILES = ("--profile", "*")

#: Each keeps running through a rollback, and mounts files from the deploy's directory that compose
#: doesn't compare. So each is made again, and reads the revision's files.
_READS_THE_DIRECTORY = frozenset({"caddy", "otel-collector", "prometheus", "grafana"})

#: Besides every service built from this repository, what writes the database.
_ALSO_WRITES = frozenset({"prefect-server"})
#: Built from this repository, and reaches the database only through the runtime.
_WRITES_NOTHING = frozenset({"squadops-console"})

_KEPT = "squadops-kept"
_KNOWN_GOOD = ":known-good-"
_REVISION = "org.opencontainers.image.revision"

#: Where each image holds the framework's files, and which they are. An agent's is the default.
_AGENT = {"/app/src/squadops": "src/squadops", "/app/adapters": "adapters"}
_CONSOLE = {
    f"/app/{name}": f"console/app/{name}" for name in ("main.py", "auth_bff.py", "session_store.py")
}
_FRAMEWORK: Mapping[str, Mapping[str, str]] = {
    "runtime-api": {
        **_AGENT,
        "/app/infra/migrations": "infra/migrations",
        "/app/config": "config",
    },
    "sandbox-service": {**_AGENT, "/app/config": "config"},
    "squadops-console": _CONSOLE,
}

#: Written by the image's build and in no commit: the prompt pack's stamp (#353).
_BUILD_WRITES = frozenset({"src/squadops/prompts/fragments/manifest.stamp.json"})


class Containers:
    def __init__(self, shell: Shell, *, deploy: Path, project: str) -> None:
        self._shell, self._deploy, self.project = shell, deploy, project

    def docker(self, *args: str, what: str | None = None, **more: Any) -> str:
        return self._shell.read(["docker", *args], what=what or f"docker {args[0]}", **more)

    def compose(self, *args: str, **more: Any) -> str:
        return self._shell.read(
            ["docker", "compose", *_PROFILES, *args],
            what=f"docker compose {args[0]}",
            cwd=self._deploy,
            **more,
        )

    # What runs.

    def inspected(self, *, one_off: bool = False) -> dict[str, dict]:
        """The project's containers as the engine tells them, by service: its own, or those that
        ``docker compose run`` made."""
        listed = self.docker(
            *("ps", "--all", "--quiet"),
            *("--filter", f"label=com.docker.compose.project={self.project}"),
            *("--filter", f"label=com.docker.compose.oneoff={one_off}"),
        ).split()
        if not listed:
            return {}
        found = {}
        for container in json.loads(self.docker("inspect", *listed)):
            name = container["Config"]["Labels"]["com.docker.compose.service"]
            if name not in _ENGINE:
                found[container["Id"] if one_off else name] = container
        return found

    def environments(self) -> dict[str, list[tuple[str, str]]]:
        """Each of the deploy's containers with its environment, by name: a stopped one, a one-off one
        and the engine, which compose doesn't run, too."""
        found: set[str] = set()
        for which in (f"label=com.docker.compose.project={self.project}", "name=^squadops-"):
            found |= set(self.docker("ps", "--all", "--quiet", "--filter", which).split())
        if not found:
            return {}
        shown = json.loads(self.docker("inspect", "--type", "container", *sorted(found)))
        return {
            c["Name"].lstrip("/"): [
                (name, value)
                for name, _, value in (x.partition("=") for x in c["Config"]["Env"] or ())
            ]
            for c in shown
        }

    def _built(self, name: str, container: dict) -> bool:
        """Whether compose builds this service from the repository: it names the image itself."""
        return container["Config"]["Image"] == f"{self.project}-{name}"

    def services(self) -> dict[str, Service]:
        found = {}
        for name, container in self.inspected().items():
            state = container["State"]
            built = self._built(name, container)
            found[name] = Service(
                name=name,
                image_id=container["Image"],
                revision=container["Config"]["Labels"].get(_REVISION, "none") if built else None,
                running=state["Running"],
                health=(state.get("Health") or {}).get("Status"),
            )
        return found

    def addresses(self) -> set[str]:
        """The addresses of the project's running containers."""
        return {
            network["IPAddress"]
            for container in self.inspected().values()
            for network in container["NetworkSettings"]["Networks"].values()
            if container["State"]["Running"] and network["IPAddress"]
        }

    def stop_writers(self) -> tuple[str, ...]:
        """Stop each service that writes the database, and each one-off container of the project."""

        def writers() -> dict[str, str]:
            named = {
                name: container["Id"]
                for name, container in self.inspected().items()
                if container["State"]["Running"]
                and name not in _WRITES_NOTHING
                and (name in _ALSO_WRITES or self._built(name, container))
            }
            once = {
                f"one-off {c['Name'].lstrip('/')}": key
                for key, c in self.inspected(one_off=True).items()
                if c["State"]["Running"]
            }
            return named | once

        running = writers()
        if running:
            self.docker("stop", "--time", "30", *running.values(), timeout=240)
        return tuple(sorted(writers()))

    def forget_stopped_writers(self) -> None:
        """Remove the containers of whatever writes the database, all of which are stopped. A
        service reads its password from a file as it starts, so an old container that somebody
        started once the new password was written would get in with it."""
        named = [
            c["Id"]
            for name, c in self.inspected().items()
            if name not in _WRITES_NOTHING and (name in _ALSO_WRITES or self._built(name, c))
        ]
        gone = [*named, *self.inspected(one_off=True)]
        if gone:
            self.docker("rm", *gone)  # it refuses one that runs

    # Images.

    @property
    def _kept_here(self) -> str:
        """Where this deploy's own kept images are named. Docker's names are the whole box's, and
        another deploy may keep its own beside them (#3867)."""
        return f"{_KEPT}/{self.project}/"

    def _kept(self, revision: str, service: str) -> str:
        return f"{self._kept_here}{service}{_KNOWN_GOOD}{revision}"

    def keep_images(self, revision: str, images: Mapping[str, str]) -> None:
        for service, image in images.items():
            self.docker("tag", image, self._kept(revision, service))

    def kept_images(self, revision: str, services: Collection[str]) -> dict[str, str | None]:
        return {s: self._image_id(self._kept(revision, s)) for s in services}

    def _image_id(self, name: str) -> str | None:
        done = self._shell.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", name],
            what="docker image inspect",
            ok=(0, 1),
        )
        return done.stdout.decode().strip() or None

    def forget_images(self, keep: Collection[str]) -> None:
        """Remove the tags ``keep_images`` made for any other revision than these. A tag of another
        deploy's, or one that a person made, is never this deploy's to remove."""
        listed = self.docker(
            *("image", "ls", "--format", "{{.Repository}}:{{.Tag}}"),
            *("--filter", f"reference={self._kept_here}*"),
        ).split()
        gone = [
            name
            for name in listed
            if name.startswith(self._kept_here)
            and _KNOWN_GOOD in name
            and name.partition(_KNOWN_GOOD)[2] not in keep
        ]
        if gone:
            self.docker("image", "rm", *gone)

    def place_images(self, images: Mapping[str, str]) -> None:
        """Point the name compose runs each service by at the image it is to run."""
        described = json.loads(self.compose("config", "--format", "json"))["services"]
        for service, image in images.items():
            if service not in described:
                raise DeployHostError(f"the revision's compose file has no service {service}")
            name = described[service].get("image") or f"{self.project}-{service}"
            self.docker("tag", image, name)
            if self._image_id(name) != image:
                raise DeployHostError(f"{name} doesn't resolve to the image it was pointed at")

    # Starting, with no build and no pull.

    def start(self, services: Sequence[str]) -> None:
        for again in (False, True):
            these = [s for s in services if (s in _READS_THE_DIRECTORY) is again]
            if these:
                self.compose(
                    *("up", "--detach", "--no-build", "--no-deps", "--pull", "never", "--wait"),
                    *(["--force-recreate"] if again else []),
                    *these,
                    timeout=600,
                )
        now = self.services()
        for service in services:
            if service not in now or not now[service].well:
                said = now[service].says() if service in now else "there is no container"
                raise DeployHostError(f"{service} didn't start: {said}")

    # The framework's files (§3.6).

    def framework_files(self, commit: Mapping[str, str]) -> dict[str, FileReading]:
        """Each running container's files against ``commit``: every path that any image holds, with
        git's id of its content."""
        return {
            name: self._files_of(container["Id"], _FRAMEWORK.get(name, _AGENT), commit)
            for name, container in self.inspected().items()
            if self._built(name, container) and container["State"]["Running"]
        }

    @staticmethod
    def framework_paths() -> list[str]:
        """Every path of the repository that some image holds and the baseline reads."""
        held = [*_FRAMEWORK.values(), _AGENT]
        return sorted({path for paths in held for path in paths.values()})

    def _files_of(
        self, container: str, paths: Mapping[str, str], commit: Mapping[str, str]
    ) -> FileReading:
        found: dict[str, str] = {}
        for inside, path in paths.items():
            found |= self._copied_out(container, inside, path)
        expected = {
            path: blob
            for path, blob in commit.items()
            if any(path == p or path.startswith(f"{p}/") for p in paths.values())
        }
        compiled = {x for x in found if "/__pycache__/" in x and x.endswith(".pyc")}
        read = set(found) - compiled - _BUILD_WRITES
        return FileReading(
            read=len(read & set(expected)),
            differs=tuple(sorted(x for x in read & set(expected) if found[x] != expected[x])),
            missing=tuple(sorted(set(expected) - read)),
            unknown=tuple(sorted(read - set(expected))),
        )

    def _copied_out(self, container: str, inside: str, path: str) -> dict[str, str]:
        """Git's id of each file under one of a container's paths. The files are streamed out and
        read, and nothing of the container's is run."""
        done = self._shell.run(
            ["docker", "cp", f"{container}:{inside}", "-"], what="docker cp", ok=(0, 1)
        )
        if done.returncode:
            return {}  # it isn't there, and every file of it reads as missing
        found = {}
        with tarfile.open(fileobj=io.BytesIO(done.stdout), mode="r|") as archive:
            for member in archive:
                # The archive's first part is the path's own last name.
                name = "/".join([path, *Path(member.name).parts[1:]])
                if member.isfile():
                    held = archive.extractfile(member)
                    assert held is not None
                    content = held.read()
                    head = f"blob {len(content)}\0".encode()
                    found[name] = hashlib.sha1(head + content, usedforsecurity=False).hexdigest()
                elif not member.isdir():
                    found[name] = f"not a file: {member.type!r}"
        return found
