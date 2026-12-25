"""``scripts/dev/audit_dependencies.sh``'s reading of the evaluator's npm audit (#1205, #2455, #2644).

Entered at the script, as CI runs it, with fake ``pip-audit`` and ``npm`` first on the PATH, so
nothing reaches a registry. What bugs would these catch?
- an audit whose endpoint didn't answer read as one that found nothing, so every accepted advisory
  looks fixed and the script advises deleting their reasons (main's run 39711921204, a 503);
- a report that wasn't read at all passing the job;
- a new advisory, or an accepted one, read the wrong way round;
- a machine with no npm auditing the lock with another npm than the evaluator installs it with.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "dev" / "audit_dependencies.sh"
#: The accepted list each test hands the script (``EVALUATOR_AUDIT_IGNORE``), invented: the
#: repository's own list is empty since the evaluator's ``-6``, so it can't be the fixture.
ACCEPTED = ("GHSA-aaaa-0000-0001", "GHSA-aaaa-0000-0002", "GHSA-aaaa-0000-0003")


def _report(*advisories: str) -> str:
    return json.dumps(
        {
            "vulnerabilities": {
                f"pkg{i}": {
                    "via": [
                        {
                            "url": f"https://github.com/advisories/{a}",
                            "name": f"pkg{i}",
                            "severity": "moderate",
                            "title": "an invented advisory",
                        }
                    ]
                }
                for i, a in enumerate(advisories)
            }
        }
    )


def _run(
    tmp_path: Path,
    npm_output: str,
    npm_exit: int,
    accepted: tuple[str, ...] = ACCEPTED,
    has_npm: bool = True,
) -> subprocess.CompletedProcess:
    ignore = tmp_path / "audit-ignore.txt"
    ignore.write_text("# invented\n" + "".join(f"{a}  # a reason\n" for a in accepted))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "npm-output.json").write_text(npm_output)
    answer = f"cat '{tmp_path / 'npm-output.json'}'\nexit {npm_exit}\n"
    fakes = {"pip-audit": "#!/bin/sh\necho 'No known vulnerabilities found'\n"}
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    if has_npm:
        fakes["npm"] = f"#!/bin/sh\n{answer}"
    else:
        # Only what the script itself runs, so this machine's own npm isn't on the PATH.
        path = str(bin_dir)
        for program in ("cat", "dirname", "head", "python3", "sed"):
            (bin_dir / program).symlink_to(shutil.which(program))
        fakes["docker"] = f"#!/bin/sh\necho \"$*\" > '{tmp_path / 'docker-asked'}'\n{answer}"
    for name, body in fakes.items():
        fake = bin_dir / name
        fake.write_text(body)
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "PATH": path, "EVALUATOR_AUDIT_IGNORE": str(ignore)}
    return subprocess.run(
        [shutil.which("bash"), str(SCRIPT)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "npm_output",
    [
        json.dumps({"message": "503 Service Unavailable", "error": {"summary": "", "detail": ""}}),
        "npm error audit endpoint returned an error",
    ],
    ids=["the-endpoint-answered-an-error", "no-json-at-all"],
)
def test_an_audit_that_read_nothing_says_not_run_and_never_calls_an_accepted_id_stale(
    tmp_path, npm_output
):
    done = _run(tmp_path, npm_output, npm_exit=1)

    assert done.returncode == 1
    assert "NOT RUN" in done.stderr
    assert "delete from audit-ignore" not in done.stdout + done.stderr


@pytest.mark.parametrize(
    ("advisories", "returncode", "line"),
    [
        (ACCEPTED, 0, "ACCEPTED"),
        ((*ACCEPTED, "GHSA-aaaa-bbbb-cccc"), 1, "NEW      GHSA-aaaa-bbbb-cccc"),
        (ACCEPTED[1:], 1, "no longer reported"),
    ],
    ids=["only-accepted", "a-new-advisory", "an-accepted-one-gone"],
)
def test_a_report_that_was_read_is_judged_against_the_accepted_ids(
    tmp_path, advisories, returncode, line
):
    done = _run(tmp_path, _report(*advisories), npm_exit=0 if advisories == ACCEPTED else 1)

    assert (done.returncode, line in done.stdout) == (returncode, True)
    assert "NOT RUN" not in done.stderr


def test_an_empty_accepted_list_passes_a_clean_report_and_fails_any_advisory(tmp_path):
    """The evaluator's state since ``-6``: nothing accepted. Bugs caught: an empty list read as a
    missing one, so a clean lock fails the job; or every advisory waved through."""
    for name in ("clean", "dirty"):
        (tmp_path / name).mkdir()
    clean = _run(tmp_path / "clean", _report(), npm_exit=0, accepted=())
    dirty = _run(tmp_path / "dirty", _report("GHSA-aaaa-bbbb-cccc"), npm_exit=1, accepted=())

    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert (dirty.returncode, "NEW      GHSA-aaaa-bbbb-cccc" in dirty.stdout) == (1, True)


def test_a_machine_without_npm_audits_with_the_npm_the_evaluator_installs_with(tmp_path):
    """Bug caught: an image named in the script itself, which stayed on Node 20 when the evaluator
    moved (#3631), or a base the script no longer finds, so docker is asked for an image ``npm``."""
    dockerfile = (REPO / "infra/evaluator/Dockerfile").read_text()
    base = re.search(r"^FROM (node:\S+)", dockerfile, re.M).group(1)

    done = _run(tmp_path, _report(*ACCEPTED), npm_exit=0, has_npm=False)

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ACCEPTED") == len(ACCEPTED)
    assert f" {base} npm audit --package-lock-only " in (tmp_path / "docker-asked").read_text()
