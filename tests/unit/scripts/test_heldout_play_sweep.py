"""The sweep of a played product's held-out scenarios (#3534; the held-out design §5, items 4 and 5),
from its command to what each place on the deploy answers. Every scenario here is invented.

What stands in is ``docker``: a program first on ``PATH`` that answers from a folder, so no test can
reach a live deploy.

What bugs would these catch?
- a kind of place that isn't searched, or is searched and not named: a table, an agent's file, a
  container's log, an old version in the Project's clone, an artifact, the audit log, a backup;
- the search printing the value it found;
- a short value missed in a layout its store writes, or read into a longer number, or into one that
  has nothing to do with its place;
- a place that didn't answer, or a play that was never recorded, read as a clean sweep;
- a copy of the database left in a volume, which the sweep passes over in silence;
- the evidence store, or a backup's queued play, read as a leak;
- a file changed since the set was registered, or two files run together, searched for anyway;
- a command of the reviewer's page that the shell, a host or the script refuses.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from squadops.scenarios.markers import PlayValue
from squadops.scenarios.play_sets import play_set_of

_REPO = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO / "scripts" / "dev" / "heldout_play_sweep.py"
_spec = importlib.util.spec_from_file_location("heldout_play_sweep", _SCRIPT)
play_sweep = importlib.util.module_from_spec(_spec)
sys.modules["heldout_play_sweep"] = play_sweep
_spec.loader.exec_module(play_sweep)

PROJECT = "prj-orchard"
SECRET = "Ostrich ledger eighty"
SHORT = 47
CLEAN = "nothing of the scenario"

#: Answers as the deploy's containers would, from the folder it is given.
_DOCKER = """#!{python}
import pathlib, shutil, subprocess, sys, tempfile
world, asked = pathlib.Path({world!r}), sys.argv[1:]
with (world / "asked.txt").open("a") as f:
    f.write(" ".join(asked) + "\\n")
def answer(path):
    if not path.is_file():
        sys.exit(1)
    shutil.copyfileobj(path.open("rb"), sys.stdout.buffer)
if asked[0] == "ps":  # with -a, the stopped ones too
    folders = ["containers", "mounts"] if asked[1] in ("-a", "-aq", "-qa") else ["containers"]
    print("\\n".join({{p.name for folder in folders for p in (world / folder).iterdir()}}))
elif asked[0] == "logs":
    answer(world / "logs" / asked[1])
elif asked[:3] == ["inspect", "-f", "{{{{.Image}}}}"]:
    print("sha256:runtime")
elif asked[0] == "inspect":  # what each container has mounted
    for name in asked[3:]:
        mounts = world / "mounts" / name
        print(mounts.read_text() if mounts.exists() else "")
elif asked[:2] == ["volume", "ls"]:
    print("\\n".join(sorted(p.name for p in (world / "volumes").iterdir())))
elif asked[0] == "run":  # the program itself, over a copy of what was mounted and nothing else
    with tempfile.TemporaryDirectory() as root:
        for name in [mount.split(":")[0] for flag, mount in zip(asked, asked[1:]) if flag == "-v"]:
            shutil.copytree(world / "volumes" / name, pathlib.Path(root) / name)
        sys.exit(subprocess.run(["sh", "-c", asked[-1].replace("/volumes", root)]).returncode)
elif "pg_dump" in asked:
    answer(world / "databases" / asked[asked.index("-d") + 1])
elif "pg_restore" in asked:
    shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)
elif "cat-file" in asked:
    answer(world / "clone")
else:  # docker exec -i -u root <container> python3 - <root>...
    at = asked.index("python3")
    roots = [str(world / "containers" / asked[at - 1]) + root for root in asked[at + 2:]]
    sys.exit(subprocess.run([sys.executable, "-", *roots]).returncode)
"""


def _scenario(scenario_id: str = "s-1", said: str = SECRET) -> dict:
    observe = {"kind": "gui_state", "path": "@player.PlayerGui.Basket.Count", "state": "text"}
    return {
        "schema": "squadops.scenario/1",
        "scenario_id": scenario_id,
        "reader": "roblox-studio/1",
        "setup": [],
        "steps": [{"action": "click_gui", "path": "@player.PlayerGui.Basket.Open"}],
        "assertions": [
            {"id": "a-1", "observe": observe, "expect": {"op": "equals", "value": said}},
            {"id": "a-2", "observe": observe, "expect": {"op": "less_than", "value": SHORT}},
        ],
        "named_assertion": "a-1",
    }


def _table(name: str, *rows: str) -> str:
    return "\n".join([f"COPY public.{name} (id, body) FROM stdin;", *rows, "\\.", ""])


class World:
    """A deploy in a folder, clean but for the evidence store, which holds the play."""

    def __init__(self, root: Path, *documents: dict) -> None:
        self.root, self.documents = root, documents or (_scenario(),)
        lib = play_sweep._sweep()
        places = {c: list(roots) for c, roots in lib.SERVICE_ROOTS.items()}
        places["squadops-runtime-api"].append(f"/app/data/artifacts/{PROJECT}")
        places |= {agent: list(lib.AGENT_ROOTS) for agent in lib.expected_agents()}
        for container, roots in places.items():
            for folder in roots:
                self.write(f"containers/{container}{folder}/a.txt", CLEAN)
            self.write(f"logs/{container}", CLEAN)
        for db in lib.DATABASES:
            self.write(f"databases/{db}", _table("notes", f"1\t{CLEAN}"))
        self.write("databases/squadops", _table("scenario_held_out_plays", *self.evidence()))
        self.write("clone", CLEAN)
        self.write("volumes/deploy_data/PG_VERSION", "15")
        self.write("mounts/squadops-runtime-api", "deploy_data ")
        for record in play_sweep.HOST_RECORDS:
            self.write(f"checkout/{record}/a.txt", CLEAN)
        for document in self.documents:
            self.write(f"files/{document['scenario_id']}.yaml", yaml.safe_dump(document))

    def write(self, path: str, text: str) -> Path:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def evidence(self) -> list[str]:
        """A row for each play, as the runtime records it: its scenario by digest."""
        digests = dict(play_set_of(PROJECT, self.documents).scenarios)
        said = [d["assertions"][0]["expect"]["value"] for d in self.documents]
        return [
            f"{i}\t" + json.dumps({"scenario_digest": digest, "expected": value})
            for (i, digest), value in zip(digests.items(), said, strict=True)
        ]

    def asked(self) -> str:
        file = self.root / "asked.txt"
        return file.read_text() if file.exists() else ""

    def sweep(self, *more: str, digest: str = "", plays: list[str] | None = None) -> int:
        files = (
            [str(f) for f in sorted((self.root / "files").iterdir())] if plays is None else plays
        )
        named = digest or play_set_of(PROJECT, self.documents).digest
        asked = [f"--play={f}" for f in files]
        return play_sweep.main(["--project", PROJECT, "--digest", named, *asked, *more])


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def world(tmp_path, monkeypatch):
    _program(tmp_path / "bin/docker", _DOCKER.format(python=sys.executable, world=str(tmp_path)))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(play_sweep, "ROOT", tmp_path / "checkout")
    return World(tmp_path)


def _report(capsys) -> dict:
    said = capsys.readouterr()
    assert SECRET not in said.out + said.err
    return json.loads(said.out)


def test_a_play_that_is_in_the_evidence_store_and_nowhere_else_is_a_clean_sweep(world, capsys):
    assert world.sweep() == 0

    report = _report(capsys)
    assert report["evidence_store"] == {"s-1 assertion 1": 1}
    assert (report["found"], report["not_searched"]) == ({}, {})
    assert {"database langfuse", "log squadops-neo", "the Project's clone"} <= set(
        report["searched"]
    )


@pytest.mark.parametrize(
    ("planted", "named"),
    [
        ("databases/langfuse", "database langfuse, table notes"),
        ("logs/squadops-runtime-api", "log squadops-runtime-api"),
        ("clone", "the Project's clone"),
        ("containers/squadops-neo/tmp/a.txt", "container squadops-neo: "),
        ("containers/squadops-sandbox-service/tmp/a.txt", "container squadops-sandbox-service: "),
        (f"containers/squadops-runtime-api/app/data/artifacts/{PROJECT}/a.txt",
         "the Project's artifacts: "),
        ("checkout/data/audit/a.txt", "host "),
        ("checkout/var/a.txt", "host "),
    ],
)  # fmt: skip
@pytest.mark.parametrize(
    "leak",
    [SECRET, '{"path": "@player.PlayerGui.Basket.Count", "expect": {"value": 47}}'],
    ids=["a text", "a short number beside its place"],
)
def test_a_value_is_found_in_every_kind_of_place_and_never_printed(
    world, capsys, planted, named, leak
):
    text = _table("notes", f"1\t{leak}") if planted.startswith("databases") else f"it said {leak}."
    world.write(planted, text)

    assert world.sweep() == 1

    [(place, values)] = _report(capsys)["found"].items()
    assert place.startswith(named)
    assert list(values) == ["s-1 assertion 1" if leak == SECRET else "s-1 assertion 2"]


def test_a_settled_play_that_kept_its_scenario_is_a_leak(world, capsys):
    """A play's scenario is taken out of the queue's own store once it ends (SIP-0113 §10aj)."""
    evidence = _table("scenario_held_out_plays", *world.evidence())
    world.write("databases/squadops", evidence + _table("remote_operations", f"1\t{SECRET}"))

    assert world.sweep() == 1

    assert _report(capsys)["found"] == {
        "database squadops, table remote_operations": {"s-1 assertion 1": 1}
    }


_NEAR = ("Basket.Count", "a-1")
_FORTY_SEVEN = PlayValue("assertion 2", numbers=("47",), beside=_NEAR)
_PART = PlayValue("assertion 3", text="3/5", beside=_NEAR)
_POINT = PlayValue("setup 1", numbers=("7319.25", "4", "-88.5"))
_LONG = PlayValue("assertion 4", numbers=("73194.2586",))


@pytest.mark.parametrize(
    ("value", "text", "found"),
    [
        (_FORTY_SEVEN, '{"expect":{"op":"less_than","value":47},"path":"Basket.Count"}', 1),
        (_FORTY_SEVEN, "path: Basket.Count\n  value: 47.0\n", 1),
        (_FORTY_SEVEN, r"{\"id\": \"a-1\", \"expected\": 47}", 1),
        (_PART, "a-1 read 3/5", 1),
        (_POINT, '{"point": [7319.25, 4.0, -88.5]}', 1),
        (_POINT, "point:\n    - 7319.25\n    - 4\n    - -88.5\n", 1),
        (_POINT, r'"{\n  \"point\": [\n    7319.25,\n    4,\n    -88.5\n  ]\n}"', 1),
        (_LONG, "it read 73194.2586, then stopped", 1),
        # Part of a longer number or word, at the window's end too.
        (_FORTY_SEVEN, "Basket.Count 471, 147, 47.5, 1.47 and v47", 0),
        (_FORTY_SEVEN, "Basket.Count" + " " * 298 + "471", 0),
        (_PART, "a-1 read 13/5 and 3/50", 0),
        (_LONG, "173194.2586 and 73194.25861", 0),
        # No place, too far from it, or an id that is part of another.
        (_FORTY_SEVEN, "the value is 47", 0),
        (_FORTY_SEVEN, "Basket.Count" + " " * 301 + "47", 0),
        (_FORTY_SEVEN, "run-a-1-b: 47", 0),
        # The same three numbers in another order.
        (_POINT, "[4, 7319.25, -88.5]", 0),
    ],
)
@pytest.mark.parametrize("as_data", [str, str.encode], ids=["a-row", "a-file"])
def test_a_value_is_told_from_text_that_only_looks_like_it(value, text, found, as_data):
    search = play_sweep.search_for(value)

    assert play_sweep._sweep().occurrences(as_data(text), search) == found


def test_a_backup_may_hold_the_evidence_and_a_queued_play_and_nothing_else(world, capsys):
    held = [f"1\t{SECRET}"]
    backup = world.write(
        "nightly.dump",
        _table("scenario_held_out_plays", *held)
        + _table("remote_operations", *held)
        + _table("memory_records", *held),
    )

    assert world.sweep("--backup", str(backup)) == 1

    report = _report(capsys)
    once = {"s-1 assertion 1": 1}
    assert report["found"] == {"backup nightly.dump, table memory_records": once}
    assert report["backups"] == {
        "backup nightly.dump": {"scenario_held_out_plays": once, "remote_operations": once}
    }


@pytest.mark.parametrize(
    ("missing", "place"),
    [
        ("databases/langfuse", "database langfuse"),
        ("logs/squadops-neo", "log squadops-neo"),
        ("clone", "the Project's clone"),
        ("containers/squadops-neo", "container squadops-neo"),
        (
            f"containers/squadops-runtime-api/app/data/artifacts/{PROJECT}",
            "the Project's artifacts",
        ),
        ("checkout/var", "host "),
        ("volumes", "the volumes that nothing running uses"),
    ],
)
def test_a_place_that_doesnt_answer_is_named_and_the_sweep_isnt_clean(
    world, capsys, missing, place
):
    (world.root / missing).rename(world.root / "gone")

    assert world.sweep() == 1

    report = _report(capsys)
    assert report["found"] == {}
    assert [name for name in report["not_searched"] if name.startswith(place)]


def test_a_database_at_rest_in_a_volume_is_named_and_isnt_clean(world, capsys):
    """#3775: a rehearsal had left a whole copy of the deploy's database, with eight held-out plays
    in it, and the sweep said that every place was searched. The deploy's own database is in use, so
    it is neither named nor mounted."""
    world.write("volumes/left-over/PG_VERSION", "15")
    world.write("mounts/a-stopped-trial", "left-over ")
    world.write("volumes/deeper/18/docker/PG_VERSION", "18")
    world.write("volumes/another-programs/a.txt", CLEAN)

    assert world.sweep() == 1

    report = _report(capsys)
    assert (report["found"], sorted(report["not_searched"])) == (
        {},
        ["volume deeper", "volume left-over"],
    )
    [looked] = [line for line in world.asked().splitlines() if line.startswith("run ")]
    assert sorted(re.findall(r"-v (\S+)", looked)) == [
        f"{name}:/volumes/{name}:ro" for name in ("another-programs", "deeper", "left-over")
    ]
    assert {"--rm", "--network none"} <= set(re.findall(r"--rm|--network \S+", looked))


def test_a_play_the_evidence_store_doesnt_hold_makes_the_sweep_say_nothing(world, capsys):
    """Run before the play, or against another deploy: a clean answer would prove nothing."""
    world.write("databases/squadops", _table("scenario_play_sets", *world.evidence()[:0]))

    assert world.sweep() == 1

    assert _report(capsys)["plays_not_in_the_evidence_store"] == ["s-1"]


def test_only_the_registered_files_are_searched_for(world, capsys):
    registered = play_set_of(PROJECT, world.documents).digest
    world.write("files/s-1.yaml", yaml.safe_dump(_scenario(said="Another text entirely")))

    assert world.sweep(digest=registered) == 2

    assert "not the one named" in capsys.readouterr().err
    assert world.asked() == ""


@pytest.mark.parametrize(
    ("parted", "code"), [("---\n", 0), ("", 2)], ids=["parted", "run-together"]
)
def test_a_set_on_standard_input_is_whole_or_refused(
    tmp_path, world, monkeypatch, capsys, parted, code
):
    """The custodian sends the files over a connection, so none rests on the deploy's host. Two run
    together read as one mapping, whose later half wins."""
    import io

    two = World(tmp_path, _scenario("s-1"), _scenario("s-2", said="Quince ledger ninety"))
    sent = parted.join(yaml.safe_dump(d) for d in two.documents)
    monkeypatch.setattr(sys, "stdin", io.StringIO(sent))

    assert two.sweep(plays=["-"]) == code

    if code == 0:
        assert _report(capsys)["evidence_store"] == {"s-1 assertion 1": 1, "s-2 assertion 1": 1}


def test_on_the_workers_host_only_the_folders_named_are_read(world, tmp_path, capsys):
    logs = world.write("worker/play.log", f"typed {SECRET}").parent
    (logs / "autosave.rbxl").write_bytes(b"<roblox!\x89\xff" + b"\0" * 40)

    assert world.sweep("--only-host-roots", "--host-root", str(logs)) == 1

    report = _report(capsys)
    assert report["found"] == {f"host {logs}: {logs / 'play.log'}": ["s-1 assertion 1"]}
    assert report["not_searched"] == {f"host {logs}: {logs / 'autosave.rbxl'}": "compressed"}
    assert world.asked() == ""


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read every folder")
def test_a_folder_the_search_may_not_read_is_named_and_isnt_clean(world, tmp_path, capsys):
    logs = world.write("worker/play.log", CLEAN).parent
    closed = logs / "closed"
    closed.mkdir()
    closed.chmod(0)
    try:
        code = world.sweep("--only-host-roots", "--host-root", str(logs))
    finally:
        closed.chmod(0o700)

    assert code == 1
    assert _report(capsys)["not_searched"] == {f"host {logs}: {closed}": "it may not be read"}


def test_the_reviewers_page_is_followed_as_it_is_written(tmp_path, world, monkeypatch):
    """Its section 8, in its order and for a set of two: before the play, a backup while it plays,
    after it, and then the worker's host. ``ssh`` stands in as the shell a host starts for a
    command."""
    world = World(tmp_path, _scenario("s-1"), _scenario("s-2", said="Quince ledger ninety"))
    page = (_REPO / "docs/ops/HELD_OUT_REVIEW_RUNBOOK.md").read_text(encoding="utf-8")
    section = re.search(r"^## 8\. .*?(?=^## |\Z)", page, re.S | re.M).group()
    blocks = re.findall(r"^```bash\n(.*?)^```", section, re.S | re.M)
    before, backup, after, _refusals, _answers, worker = blocks  # test_heldout_refusals.py has two
    send, checkout, home = before.splitlines()[0], world.root / "checkout", world.root / "home"
    for name in ("heldout_sweep.py", "heldout_play_sweep.py", "ops/backup_db.sh"):
        _program(checkout / "scripts/dev" / name, (_SCRIPT.parent / name).read_text())
    shutil.copy(_REPO / "docker-compose.yml", checkout)
    _program(checkout / ".venv/bin/python", f'#!/bin/sh\nexec {sys.executable} "$@"\n')
    _program(world.root / "bin/ssh", '#!/bin/sh\nexec sh -c "$2"\n')
    monkeypatch.setenv("PYTHONPATH", f"{_REPO / 'src'}{os.pathsep}{_REPO}")
    monkeypatch.setenv("HOME", str(home))
    played = _table("scenario_held_out_plays", *world.evidence())
    world.write("home/squadops-backups/squadops-nightly.dump", played)
    world.write("home/Library/Logs/squadops/worker.log", CLEAN)
    world.write("home/Library/Logs/Roblox/studio.log", f"typed {SECRET}")
    filled = {
        "<host>": "deploy", "<worker-host>": "worker", "<checkout>": str(checkout),
        "<folder>": str(world.root / "queued"), "<project>": PROJECT,
        "<digest>": play_set_of(PROJECT, world.documents).digest,
    }  # fmt: skip

    def follow(block: str, answer: str = "") -> dict:
        for placeholder, value in filled.items():
            block = block.replace(placeholder, value)
        ran = subprocess.run(
            ["bash", "-c", f"{send}\n{block}"],
            cwd=world.root / "files",
            capture_output=True,
            text=True,
        )
        assert ran.stderr == "" or not answer, ran.stderr
        return json.loads((world.root / "files" / answer).read_text()) if answer else {}

    world.write("databases/squadops", _table("remote_operations"))
    early = follow(before, "before.json")
    world.write("databases/squadops", _table("remote_operations", f"1\t{SECRET}"))
    follow(backup)
    world.write("databases/squadops", played)
    late = follow(after, "after.json")
    on_the_worker = follow(worker, "worker.json")

    both = {"s-1 assertion 1": 1, "s-2 assertion 1": 1}
    assert early["plays_not_in_the_evidence_store"] == ["s-1", "s-2"]
    assert (late["evidence_store"], late["plays_not_in_the_evidence_store"]) == (both, [])
    assert (late["found"], late["not_searched"]) == ({}, {})
    assert sorted(late["backups"].values(), key=str) == [
        {"remote_operations": {"s-1 assertion 1": 1}},
        {"scenario_held_out_plays": both},
    ]
    assert [*on_the_worker["found"].values()] == [["s-1 assertion 1"]]
    assert on_the_worker["searched"] == [
        f"host {home}/Library/Logs/Roblox: 1 files",
        f"host {home}/Library/Logs/squadops: 1 files",
    ]
