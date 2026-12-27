"""``bootstrap.sh local-spark`` on a clean DGX Spark (#3707).

What bug would this catch? A Spark left without its memory protection after its first run. The
profile's declaration was read with ``.venv`` before ``.venv`` was made, the unread profile passed
for one that declares nothing, and the bootstrap ended with "Bootstrap complete" (#1178 is what
that protection is for).

Run, not read, as for the PC. The profile is read by the project's own readers, from the real file.
"""

from __future__ import annotations

import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

from squadops.bootstrap.setup.profile import load_bootstrap_profile
from tests.unit.bootstrap.clean_machine import REPO, program
from tests.unit.bootstrap.test_bootstrap_on_a_clean_pc import CleanPC

PROFILE = "config/profiles/bootstrap/local-spark.yaml"
UPLOAD = "scripts/maintainer/upload_prompts_to_langfuse.py"

#: Runs its command, with /etc inside the stand-in and never the machine the test runs on. Nobody is
#: root here, so a file's owner is left out.
SUDO = """#!/bin/sh
[ "$1" != -n ] || shift
for word; do
    shift
    case "$word" in -o|-g|root) continue ;; /etc/*) word="$MACHINE$word" ;; esac
    set -- "$@" "$word"
done
exec "$@"
"""
#: Docker with Compose, as the Spark ships it. A service is up as soon as it is asked for, and Ollama
#: is one of them (#2249): its own answer to a model it can't find is the one a pull gets.
DOCKER = """#!/bin/sh
case "$*" in
"compose ps --services"*) echo postgres ;;
"exec squadops-ollama ollama pull"*)
    echo "docker $*" >> "$MACHINE/log"
    [ "$5" != "$BROKEN" ] || { echo "Error: pull model manifest: file does not exist" >&2; exit 1; } ;;
esac
"""
LOGS_AND_MAY_BREAK = """#!/bin/sh
echo "${0##*/} $*" >> "$MACHINE/log"
case "${0##*/} $*" in "$BROKEN"*) echo "${0##*/}: refused" >&2; exit 1 ;; esac
"""
#: The system's python3 is the project's version, and docker is there for it to ask.
PYTHON3 = """#!/bin/sh
case "$1" in
--version) echo "Python 3.12.3" ;;
-c) exit 0 ;;
*) echo "python3 $*" >> "$MACHINE/log"; [ "$BROKEN" != credentials ] ;;
esac
"""
#: The virtual environment's: it reads the profile for real, and anything else is only logged.
VENV_PYTHON = f"""#!/bin/sh
case "$1" in
*/read_profile_*|-) exec {sys.executable} "$@" ;;
-c) exit 0 ;;
esac
echo "python $*" >> "$MACHINE/log"
"""


#: LangFuse, new: nobody has signed up. ``-d @-`` sends what curl reads on its input.
LANGFUSE = """#!/bin/sh
echo "curl $*" >> "$MACHINE/log"
case "$*" in *" -d @-"*) printf '%s ' "$(echo "$*" | grep -oE 'signup|credentials')" >> "$MACHINE/sent"
    cat >> "$MACHINE/sent"; echo >> "$MACHINE/sent" ;; esac
case "$*" in
*/api/auth/csrf*) echo '{"csrfToken": "c1"}' ;;
*/api/auth/callback/credentials*) printf 302 ;;
*/api/auth/session*) echo '{"user": {"organizations": []}}' ;;
*/api/trpc/apiKeys.create*)
    echo '{"result": {"data": {"json": {"publicKey": "example-public", "secretKey": "example-secret"}}}}' ;;
*/api/trpc/*) echo '{"result": {"data": {"json": {"id": "id-1"}}}}' ;;
*) ;;
esac
"""
SED = f"""#!/bin/sh
echo "sed $*" >> "$MACHINE/log"
exec {shutil.which("sed")} "$@"
"""
#: What reads LangFuse's answers is a line of Python, run for real.
PYTHON3_READS_JSON = f"""#!/bin/sh
case "$1 $2" in "-c import sys,json"*) echo "python3 $*" >> "$MACHINE/log"; exec {sys.executable} "$@" ;; esac
"""
UPLOADER = """#!/bin/sh
case "$1" in */upload_prompts_to_langfuse.py)
    echo "$LANGFUSE_PUBLIC_KEY $LANGFUSE_SECRET_KEY" > "$MACHINE/uploader-keys" ;; esac
"""


class CleanSpark(CleanPC):
    """A Spark as NVIDIA ships it: docker with Compose, Python 3.12, and the GPU's tools."""

    PROFILE = "local-spark"

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        for folder in ("etc/default", "etc/sysctl.d"):
            (root / folder).mkdir(parents=True)
        for file in (PROFILE, UPLOAD):
            (self.checkout / file).parent.mkdir(parents=True)
            shutil.copy(REPO / file, self.checkout / file)
        for name, text in {
            "sudo": SUDO,
            "docker": DOCKER,
            "python3": PYTHON3,
            "python3.12": (root / "tools/python3.12").read_text(),
            "systemctl": LOGS_AND_MAY_BREAK,
            "sysctl": LOGS_AND_MAY_BREAK,
            "nvidia-smi": LOGS_AND_MAY_BREAK,
            "nvidia-ctk": LOGS_AND_MAY_BREAK,
            "nvidia-container-toolkit": LOGS_AND_MAY_BREAK,
            "groups": "#!/bin/sh\necho dev docker\n",
        }.items():
            program(root / "bin" / name, text)
        program(root / "tools/venv-python", VENV_PYTHON)
        (root / "installed").write_text("docker.io\ndocker-compose-plugin\n")
        self.archive("git curl earlyoom")


@pytest.fixture
def spark(tmp_path) -> CleanSpark:
    return CleanSpark(tmp_path)


def test_a_clean_spark_has_its_memory_protection_after_the_first_run(spark):
    declared = load_bootstrap_profile("local-spark").memory_containment

    done = spark.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert "earlyoom" in spark.installed()
    assert (
        f'EARLYOOM_ARGS="-m {declared.free_memory_percent} -s {declared.free_swap_percent}"'
        in (spark.root / "etc/default/earlyoom").read_text()
    )
    protection = ["systemctl enable earlyoom", "systemctl restart earlyoom"]
    assert [x for x in spark.log("systemctl") if "earlyoom" in x] == protection
    assert spark.log("sysctl") == [f"sysctl -w vm.swappiness={declared.swappiness}"]
    assert spark.log("pip ") == [
        "pip install -e .",
        "pip install -r tests/requirements.txt -c ci-constraints.txt",
    ]


@pytest.mark.parametrize(
    ("broken", "named", "never_ran"),
    [
        ("nvidia-ctk cdi generate", "The GPU's device spec", "apt-get "),
        ("tests/requirements.txt", "The Python packages", "apt-get install -y -qq earlyoom"),
        ("earlyoom", "The memory containment", "python3 "),
        ("systemctl restart earlyoom", "The memory containment", "python3 "),
        ("sysctl -w", "The memory containment", "python3 "),
        ("credentials", ".env and the deploy's credentials", "python "),
    ],
)
def test_a_step_that_fails_is_named_and_nothing_after_it_runs(spark, broken, named, never_ran):
    """Bug caught: a failed step the bootstrap goes on from. The Spark would come up with no
    protection, or with containers that can't see the GPU, and say it was complete."""
    done = spark.bootstrap(broken=broken, skip=("--skip-models",))

    assert done.returncode == 1, done.stdout + done.stderr
    assert named in done.stderr.strip().splitlines()[-1]
    assert spark.log(never_ran) == []
    assert "Bootstrap complete" not in done.stdout


def test_a_profile_that_cannot_be_read_is_not_one_that_declares_nothing(spark):
    """Bug caught: the reader's failure lost, because the loop it feeds ends well."""
    (spark.checkout / PROFILE).write_text("memory_containment: {daemon: earlyoom\n")

    done = spark.bootstrap()

    assert done.returncode == 1, done.stdout + done.stderr
    assert "The memory containment" in done.stderr.strip().splitlines()[-1]
    assert "declares no memory containment" not in done.stdout


def test_live_restore_is_turned_on_before_any_service_starts(spark):
    """#3887. Bug caught: a Spark set up without it. The first crash of the Docker daemon would stop
    the whole deploy, as it did on 2026-12-27."""
    program(spark.root / "bin/docker", LOGS_AND_MAY_BREAK)

    done = spark.bootstrap(skip=("--skip-models",))

    assert done.returncode == 0, done.stdout + done.stderr
    turned_on = spark.log().index("python3 scripts/dev/ops/docker_live_restore.py on")
    assert turned_on < spark.log().index("docker compose up -d")


def test_live_restore_that_is_refused_is_said_and_the_deploy_still_starts(spark):
    refuses = 'case "$1" in */docker_live_restore.py) exit 1 ;; esac'
    program(spark.root / "bin/python3", f"#!/bin/sh\n{refuses}\n{PYTHON3.partition(chr(10))[2]}")

    done = spark.bootstrap(skip=("--skip-models",))

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Docker's live-restore wasn't turned on" in done.stdout + done.stderr
    assert "Bootstrap complete" in done.stdout


def test_a_model_that_is_not_pulled_is_said_and_the_others_are_tried(spark):
    """Bug caught: a failed pull lost behind the next one's success. Every squad profile this box runs
    names one of these models, and the bootstrap ended without a word about the missing one."""
    models = [model.name for model in load_bootstrap_profile("local-spark").ollama_models]

    done = spark.bootstrap(broken=models[0], skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    asked = [f"docker exec squadops-ollama ollama pull {model}" for model in models]
    assert (len(models) > 1, spark.log("docker exec")) == (True, asked)
    # Not the doctor's check: the switch that follows stops Ollama, and it would have nothing to ask.
    assert "Some models weren't pulled: the output above says which" in done.stdout


def test_langfuse_is_set_up_and_no_program_has_a_secret_as_an_argument(spark):
    """#3770. Bug caught: the administrator's password on curl's command line and the new secret key on
    sed's and the uploader's, where every account on the box can read them. Or, now that each goes in
    another way, a sign-in without its password, or an ``.env`` without the key."""
    dotenv = spark.checkout / ".env"
    dotenv.write_text("LANGFUSE_ADMIN_PASSWORD=example-password\nSQUADOPS__LANGFUSE__SECRET_KEY=\n")
    program(spark.root / "bin/curl", LANGFUSE)
    (spark.root / "bin/sed").unlink()
    program(spark.root / "bin/sed", SED)
    program(spark.root / "bin/python3", f"{PYTHON3_READS_JSON}{PYTHON3.partition(chr(10))[2]}")
    program(spark.root / "tools/venv-python", f"{UPLOADER}{VENV_PYTHON.partition(chr(10))[2]}")

    done = spark.bootstrap(skip=("--skip-models",))

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Prompts uploaded to LangFuse" in done.stdout
    assert (spark.root / "uploader-keys").read_text() == "example-public example-secret\n"
    assert "SQUADOPS__LANGFUSE__SECRET_KEY=example-secret\n" in dotenv.read_text()
    sent = (spark.root / "sent").read_text().splitlines()
    assert [x.split(" ")[0] for x in sent if "example-password" in x] == ["signup", "credentials"]
    started = {x.split(" ")[0] for x in spark.log()}
    assert {"curl", "sed", "python", "python3"} <= started
    assert [x for x in spark.log() if "example-password" in x or "example-secret" in x] == []


@pytest.mark.parametrize("refused", ["callback/credentials", "apiKeys.create"])
def test_a_langfuse_set_up_that_stops_leaves_no_signed_in_session_behind(spark, refused):
    """Bug caught: the cookie file left among the temporary files when LangFuse refuses the sign-in
    or the key. It holds the administrator's session, and only the last line removed it."""
    (spark.checkout / ".env").write_text("LANGFUSE_ADMIN_PASSWORD=example-password\n")
    logs, _, answers = LANGFUSE.partition("\n" + "case")
    refuses = f'case "$*" in *{refused}*) exit 22 ;; esac'
    program(spark.root / "bin/curl", f"{logs}\n{refuses}\ncase{answers}")
    program(spark.root / "bin/python3", f"{PYTHON3_READS_JSON}{PYTHON3.partition(chr(10))[2]}")

    done = spark.bootstrap(skip=("--skip-models",))

    assert "LangFuse provisioning failed" in done.stdout
    cookies = {word for line in spark.log() for word in re.findall(r"^curl .*-c (\S+)", line)}
    assert len(cookies) == 1
    assert not Path(cookies.pop()).exists()


def test_the_gpu_specs_refresh_is_installed_for_anyone_to_read_under_a_private_umask(spark):
    """Bug caught: the drop-in's directory made with the caller's umask. Under 077 only root could
    look inside it, and the doctor, which reads the drop-in without sudo, could not. It was made by
    `install -D` before, which macOS's install doesn't have, so six of these tests failed there
    (#3721)."""
    shipped = REPO / "scripts/bootstrap/host/docker-nvidia-cdi.conf"

    done = spark.bootstrap(skip=("--skip-models",), umask=0o077)

    assert done.returncode == 0, done.stdout + done.stderr
    installed = spark.root / "etc/systemd/system/docker.service.d/10-nvidia-cdi.conf"
    assert installed.read_text() == shipped.read_text()
    modes = [stat.S_IMODE(path.stat().st_mode) for path in (installed.parent, installed)]
    assert modes == [0o755, 0o644]


def test_a_dry_run_reaches_the_end_and_changes_nothing(spark):
    """Bug caught: a dry run that installs Lune, or waits a minute for a LangFuse nobody started."""
    done = spark.bootstrap("--dry-run", skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Bootstrap complete" in done.stdout
    for step in (
        "configure the memory containment",
        "python3 scripts/dev/install_lune.py",
        "install the inference engine",
        "wait for LangFuse",
        "Upload prompts to LangFuse",
    ):
        assert f"[dry-run] {step}" in done.stdout
    assert done.stderr == ""
    assert "failed" not in done.stdout
    assert spark.installed() == ["docker.io", "docker-compose-plugin"]
    assert [x for x in spark.log() if "ensure --dry-run" not in x and " is-" not in x] == []
