"""``rebuild_and_deploy.sh`` run whole, in a checkout of its own, against a ``docker`` that writes down
what it is asked and answers as the box would. The box's Docker is never reached.

The script and its file check are the real ones. Each other step only writes down that it ran.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[3]
CHECK = "infra/prefect/require_credential.py"
REAL = (
    "scripts/dev/ops/rebuild_and_deploy.sh",
    "scripts/dev/ops/mounted_file.py",
    "scripts/dev/ops/secrets.sh",
    "scripts/dev/ops/derive_binding.sh",
    CHECK,
    "console/Caddyfile",
)
STAND_INS = (
    "scripts/dev/ops/deploy_credentials.py",
    "scripts/dev/ops/keycloak_realm_sync.py",
    "scripts/dev/ops/backup_db.sh",
    "scripts/dev/ops/ensure_test_database.sh",
    "scripts/dev/gen_console_env.sh",
    "scripts/dev/build_agent.py",
    "scripts/dev/build_evaluator_image.sh",
    "scripts/dev/build_sandbox_env_image.sh",
)
RECORD = """#!/usr/bin/env bash
echo "record_deploy.sh $*" >> "$BOX/calls"
if [ "$1" = --check ]; then printf '%s\\n' "a line of compose's own" "$RECORD" ""; fi
[ "$1" != --check ] || [ "$RECORD" = "dep_1 describes what runs" ]
"""
#: The prompts' uploader. It keeps the keys that reached it, and may be refused by the registry.
UPLOADER = """import os, sys
box = os.environ["BOX"]
open(box + "/calls", "a").write("upload_prompts_to_langfuse.py " + " ".join(sys.argv[1:]) + "\\n")
keys = [os.environ.get(f"LANGFUSE_{half}_KEY", "") for half in ("PUBLIC", "SECRET")]
open(box + "/uploader-keys", "w").write(" ".join(keys))
print("  OK  system/identity")
sys.exit(os.environ["REGISTRY_SAYS"] or 0)
"""
#: What it answers was read from Compose 5.0.1 on 2026-12-22: `ps --all` lists the one-off containers of
#: a service, a wait covers what the service depends on unless it is given `--no-deps`, and a service that
#: crashes and starts again reads as healthy.
#:
#: The checkout was just pulled and needs a value its `.env` doesn't have yet, so Compose refuses every
#: question until the credentials are written.
DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$BOX/calls"
if printf '%s\\n' "$FAILS" | grep -qxF -- "docker $*"; then echo "refused: docker $*" >&2; exit 1; fi
if [ "$1" = compose ] && ! grep -q "^deploy_credentials.py ensure" "$BOX/calls"; then
  echo "required variable NEW_VALUE is missing a value" >&2; exit 1
fi
state_of() { if [ -f "$BOX/states/$1" ]; then cat "$BOX/states/$1"; else echo "running healthy"; fi; }
case "$*" in
  "inspect --format {{.State.StartedAt}} id-"*)
    service=${!#}; service=${service#id-}; echo read >> "$BOX/started-$service"
    case " $CRASHES " in *" $service "*) grep -c read "$BOX/started-$service" ;; *) echo 1 ;; esac ;;
  "inspect "*) exit 1 ;;
  "compose config --services")
    printf '%s\\n' postgres rabbitmq redis prefect-server squadops-keycloak runtime-api squadops-console max neo $OLLAMA ;;
  "compose config --format json")
    echo '{"services": {"redis": {}, "max": {"build": {"dockerfile": "agents/Dockerfile"}},
           "neo": {"build": {"dockerfile": "agents/Dockerfile"}}}}' ;;
  "exec squadops-prefect-server cat "*) cat "$BOX/prefect-reads" ;;
  "exec squadops-caddy cat "*) cat "$BOX/checkout/console/Caddyfile" ;;
  "restart squadops-prefect-server")
    [ "$RESTART" != remounts ] || cp "$BOX/checkout/infra/prefect/require_credential.py" "$BOX/prefect-reads" ;;
  "compose port langfuse 3000") echo "0.0.0.0:3001" ;;
  "compose up -d --wait squadops-console") [ "$(state_of runtime-api)" = "running healthy" ] ;;
  "compose --profile sandbox ps -q --status running sandbox-service") printf '%s' "$SANDBOX" ;;
  "compose --profile sandbox ps -q "*) [ -z "$(state_of "${!#}")" ] || echo "id-${!#}" ;;
  "compose "*"ps "*"--format {{.State}} {{.Health}} "*)
    state_of "${!#}"
    case "$*" in *" --all "*) echo "exited " ;; esac ;;
  "compose "*"logs "*" redis") echo ">>> 'requirepass two words'" ;;
  "compose "*"logs "*"--until "*) echo "why ${!#} crashed" ;;
  "compose "*"logs "*)
    echo "the last line of ${!#}"
    echo "input_value='redis://:a-whole-one@redis:6379/0', and {'auth': True...ts-end@redis:6379/0'}" ;;
esac
"""

CREDENTIALS = "deploy_credentials.py ensure"
INFRASTRUCTURE = "docker compose up -d --wait rabbitmq postgres redis prefect-server"
RESTART = "docker restart squadops-prefect-server"
READY = "docker compose up -d --wait prefect-server"
RECORD_CHECK = "record_deploy.sh --check"
OLLAMA = "docker compose up -d --wait ollama"
#: Ollama answers. Where the deploy runs it in a container, that is once the container is started.
CURL = f"""#!/usr/bin/env bash
[ -z "$OLLAMA" ] || grep -qxF "{OLLAMA}" "$BOX/calls"
"""
#: What asks and changes nothing.
READS = (
    "docker inspect",
    "docker exec",
    "docker compose config",
    "docker compose ps",
    "docker compose --profile sandbox ps",
    "docker compose --profile sandbox logs",
)


class Deploy(NamedTuple):
    returncode: int
    said: str
    calls: list[str]

    @property
    def changes(self) -> list[str]:
        """Everything the deploy did, in order, but its reads."""
        return [call for call in self.calls if not call.startswith(READS)]

    def first(self, call: str) -> int:
        return next(i for i, made in enumerate(self.calls) if made.startswith(call))


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def deploy(
    box: Path,
    *targets: str,
    prefect_reads: str | None = "the checkout's",
    restart: str = "remounts",
    fails: Sequence[str] = (),
    states: Mapping[str, str] | None = None,
    crashes: Sequence[str] = (),
    sandbox: bool = False,
    ollama: bool = False,
    record: str = "dep_1 describes what runs",
    dotenv: str = "",
    registry_says: str = "",
) -> Deploy:
    """The script with ``targets``, or ``all``. ``prefect_reads`` is the check the running server has:
    the checkout's, an older one, or None when it can't be read. ``fails`` names whole calls that fail,
    ``states`` what a service's state reads as, where an empty one isn't running, and ``crashes`` the
    services that have started again each time they are read. With ``ollama`` the deploy runs it in a
    container, which is stopped. ``dotenv`` is the checkout's ``.env``, and ``registry_says`` why the
    prompt registry refuses the prompts."""
    checkout = box / "checkout"
    for name in REAL:
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, checkout / name)
    for name in STAND_INS:
        said = Path(name).name
        python = f'import os, sys\nopen(os.environ["BOX"] + "/calls", "a").write("{said} " + " ".join(sys.argv[1:]) + "\\n")\n'
        shell = f'#!/usr/bin/env bash\necho "{said} $*" >> "$BOX/calls"\n'
        _program(checkout / name, python if name.endswith(".py") else shell)
    _program(checkout / "scripts/dev/ops/source_hash.sh", "#!/usr/bin/env bash\necho abc1234\n")
    _program(checkout / "scripts/dev/ops/record_deploy.sh", RECORD)
    _program(checkout / "scripts/maintainer/upload_prompts_to_langfuse.py", UPLOADER)
    if dotenv:
        (checkout / ".env").write_text(dotenv)
    (box / "tmp").mkdir()
    _program(box / "bin/docker", DOCKER)
    _program(box / "bin/curl", CURL)
    if prefect_reads is not None:
        held = (ROOT / CHECK).read_text() if prefect_reads == "the checkout's" else prefect_reads
        (box / "prefect-reads").write_text(held)
    (box / "states").mkdir()
    for service, state in (states or {}).items():
        (box / "states" / service).write_text(f"{state}\n" if state else "")
    done = subprocess.run(
        ["bash", str(checkout / REAL[0]), *(targets or ("all",))],
        env={
            **os.environ,
            "PATH": f"{box / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "BOX": str(box),
            "RESTART": restart,
            "FAILS": "\n".join(fails),
            "CRASHES": " ".join(crashes),
            "SANDBOX": "a1b2c3" if sandbox else "",
            "OLLAMA": "ollama" if ollama else "",
            "RECORD": record,
            "REGISTRY_SAYS": registry_says,
            "TMPDIR": str(box / "tmp"),
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    calls = [line.strip() for line in (box / "calls").read_text().splitlines()]
    return Deploy(done.returncode, done.stdout + done.stderr, calls)
