#!/usr/bin/env python3
"""Run an authoring replay experiment (SIP-0110 §0.11–§0.12; slice 2, #2106).

Reads the captured envelopes and the lessons' cited observations from the deploy's Postgres, keeps
for each case only the lessons whose every cited observation predates its cutoff (by evidence time),
freezes the experiment manifest, and runs each case in the agent container of its role
(``authoring_replay.py``). Records go to ``var/replays/<experiment>/``, never to the store.

    python scripts/dev/run_authoring_replay.py --experiment proposals-v1 \\
        --envelope env_… [--envelope …] | --run run_… [--task-type strategy.propose_increment] \\
        --rubric lesson.criterion_already_satisfied@3 \\
        [--lessons lessons.yaml] [--static-guidance guidance.md] \\
        [--generations 3] [--seed 7] [--validity-only]

``lessons.yaml`` is a list of ``{revision_id, text, cited_observations: [source ids]}``. A manifest is
frozen: rerunning a named experiment with anything changed is refused; name a new one. A rubric the
repository holds (``src/squadops/memory/replay_rubrics/``, each file headed by its id and version) is pinned by its text:
the manifest records the named version's hash, and a version no file holds is refused (#2313).

**A skills replay** (SIP-0116 §17p; Q47) tests a skillset's skills on the deploy's own models before
any development profile requires them:

    python scripts/dev/run_authoring_replay.py --experiment roblox-skills-v1 \
        --envelope env_… --envelope env_… --envelope env_… --skill-cases roblox-skills@6 \
        [--generations 3] [--seed 7] [--validity-only] [--private-skill-cases FILE] \
        [--product-checkout DIR [--spec-argv .tools/lune run tests/run.luau]]

The envelopes are the capture: a cycle with no skills loaded, holding one envelope of each task
type the cases name. A Campaign's cycle holds them in two runs (the proposal's and the build's),
so they are named one by one; ``--run`` names a single run's. Each case (``skill_replay_cases/``, a file headed by its id and version and pinned by
its text) is authored under the baseline and under the skills its cycle would hand it, and each
skills-arm authoring is judged by its case's expectation (``judged.jsonl``). A case that expects its
emitted specs to pass is judged only when ``--product-checkout`` names a checkout of the product at
the capture's commit, with its test runtime installed: the specs are run there, on a copy, by the
product's own runner, and read by the framework's ``luau`` reader, over the files the test task
was written against (``under_test``). A case that expects its spec to discriminate has each spec
run alone there twice, without those files and with them, and the two readings judged by the
Campaign's own rule (``spec_discrimination``). Without a checkout those expectations read
``not_judged``.

A client spec an authoring emits (``<Name>.client.spec.luau``, SIP-0118 R5.19) is never laid into
that copy. Where a case expects one, it is run by the framework's own runner on this box's Lune,
from outside the copy, on the built change and before it (``client_spec_readings``).

The repository is public and a product may not be (#3378). A case that has to name the product's
own structure is held in a cases file outside the repository, named by ``--private-skill-cases``:
its cases run after the repository's, and the manifest pins both texts. Given a checkout, the
replay stops before anything runs when the repository's cases file carries one of the product's
file paths, a name its code gives by a literal, or a line its code holds, and says which cases by
count, never the fact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
_POSTGRES = "squadops-postgres"
_RUBRICS = _HERE.parents[1] / "src" / "squadops" / "memory" / "replay_rubrics"
_SKILL_CASES = _HERE / "skill_replay_cases"
_SPEC_ARGV = (".tools/lune", "run", "tests/run.luau")
_SPEC_TIMEOUT_SECONDS = 300
sys.path.insert(0, str(_HERE))
from verify_authoring_envelopes import _container_for  # noqa: E402


def _psql_json(sql: str) -> list:
    out = subprocess.run(
        ["docker", "exec", _POSTGRES, "psql", "-U", "squadops", "-d", "squadops", "-Atc", sql],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out or "[]")


def _quoted(ids: list[str]) -> str:
    if any("'" in i for i in ids):
        raise SystemExit("ids carry no quotes")
    return ", ".join(f"'{i}'" for i in ids)


def _envelopes(args) -> list[dict]:
    if args.envelope:
        where = f"envelope_id IN ({_quoted(args.envelope)})"
    else:
        where = f"run_id = '{args.run}'" + (
            f" AND task_type = '{args.task_type}'" if args.task_type else ""
        )
        if "'" in args.run or (args.task_type and "'" in args.task_type):
            raise SystemExit("ids carry no quotes")
    from squadops.memory.authoring_envelope import envelope_id

    # The body as stored (json, never jsonb: jsonb reorders the inputs' keys, #2123), and its id
    # computed as the store computed it.
    envelopes = _psql_json(
        "SELECT coalesce(json_agg(envelope ORDER BY captured_at, envelope_id), '[]') "
        f"FROM authoring_envelopes WHERE {where}"
    )
    for envelope in envelopes:
        envelope["envelope_id"] = envelope_id(envelope)
    return envelopes


def _lessons(path: Path | None):
    import yaml

    from squadops.memory.replay import CitedEvidence, ReplayLesson

    if path is None:
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    cited_ids = sorted({o for lesson in raw for o in lesson.get("cited_observations") or ()})
    found = (
        {
            row["source_id"]: row
            for row in _psql_json(
                "SELECT coalesce(json_agg(json_build_object('source_id', source_id, "
                "'observed_at', observed_at, 'cycle_id', cycle_id)), '[]') "
                f"FROM memory_observations WHERE source_id IN ({_quoted(cited_ids)})"
            )
        }
        if cited_ids
        else {}
    )
    missing = sorted(set(cited_ids) - set(found))
    if missing:
        raise SystemExit(f"cited observations the store does not hold: {missing}")
    return [
        ReplayLesson(
            revision_id=str(lesson["revision_id"]),
            text=str(lesson["text"]),
            cited=tuple(
                CitedEvidence(
                    o,
                    datetime.fromisoformat(str(found[o]["observed_at"])),
                    found[o]["cycle_id"],
                )
                for o in lesson.get("cited_observations") or ()
            ),
        )
        for lesson in raw
    ]


def _framework_sha(container: str) -> str:
    return subprocess.run(
        [
            "docker",
            "exec",
            container,
            "python",
            "-c",
            "from squadops._version import resolve_git_sha; print(resolve_git_sha())",
        ],
        capture_output=True,
        text=True,
    ).stdout.strip()


def _run_in(container: str, payload: dict) -> list[dict]:
    for script in ("authoring_reconstruct.py", "authoring_replay.py"):
        subprocess.run(
            ["docker", "cp", str(_HERE / script), f"{container}:/tmp/{script}"], check=True
        )
    with tempfile.TemporaryFile("w+") as stdin:
        json.dump(payload, stdin)
        stdin.seek(0)
        done = subprocess.run(
            ["docker", "exec", "-i", container, "python", "/tmp/authoring_replay.py"],
            stdin=stdin,
            capture_output=True,
            text=True,
        )
    if done.returncode != 0 and not done.stdout.strip():
        raise SystemExit(f"{container}: the replay failed:\n{done.stderr[-3000:]}")
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


def rubric_text(rubric_id: str) -> str | None:
    """The text a rubric id's version names, or None for a label no rubric file holds (#2313).

    The rubrics are the package's (``squadops.memory.rubrics``, SIP-0110 §5av), each file headed
    by its id and version, so an id names a text, not a label: a held rubric named at a version
    no file holds is refused, since its outputs would be read by another version's text."""
    from squadops.memory.rubrics import RubricVersionNotHeld, held_rubric_text

    try:
        return held_rubric_text(rubric_id, _RUBRICS)
    except RubricVersionNotHeld as exc:
        held = ", ".join("@" + v for v in exc.versions)
        raise SystemExit(
            f"--rubric {rubric_id}: the repository holds {exc.name} at {held}; "
            "a version is read by its own text"
        ) from exc


def plan(args, envelopes: list[dict], lessons: list) -> tuple[dict, dict]:
    """The frozen manifest and each case's eligible lessons, by evidence time."""
    from squadops.memory.replay import Arm, manifest, temporal_validity

    arms = [Arm.BASELINE]
    if lessons:
        arms.append(Arm.SCOPED_MEMORY)
    static = args.static_guidance.read_text(encoding="utf-8") if args.static_guidance else ""
    if static:
        arms.append(Arm.STATIC_GUIDANCE)
    case_lessons, excluded = {}, []
    for envelope in envelopes:
        cutoff = datetime.fromisoformat(envelope["captured_at"])
        eligible = []
        for lesson in lessons:
            verdict = temporal_validity(lesson, cutoff=cutoff, target_cycle_id=envelope["cycle_id"])
            if verdict.valid:
                eligible.append({"revision_id": lesson.revision_id, "claim": verdict.claim.value})
            else:
                excluded.append(
                    {
                        "envelope_id": envelope["envelope_id"],
                        "revision_id": lesson.revision_id,
                        "reason": verdict.reason,
                    }
                )
        case_lessons[envelope["envelope_id"]] = eligible
    frozen = manifest(
        experiment_id=args.experiment,
        created_at=datetime.now(UTC),
        envelopes=envelopes,
        arms=arms,
        generations=args.generations,
        seed=args.seed,
        lessons=lessons,
        static_guidance=static,
        rubric=args.rubric,
        rubric_text=rubric_text(args.rubric),
        framework_git_sha=args.framework_git_sha,
        excluded=excluded,
    )
    return frozen.to_dict(), case_lessons


def skill_cases_text(cases_id: str) -> tuple[object, str]:
    """The cases a ``<name>@<version>`` names, and their file's text, which the manifest pins.
    A name no file holds, or a version of it no file holds, is refused."""
    from squadops.memory.skill_replay import SkillCasesError, read_cases

    name, _, version = cases_id.rpartition("@")
    held: dict[str, tuple[object, str]] = {}
    for path in sorted(_SKILL_CASES.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        try:
            cases = read_cases(text)
        except SkillCasesError as exc:
            raise SystemExit(f"{path.name}: {exc}") from exc
        if cases.name == name:
            held[cases.version] = (cases, text)
    if version not in held:
        versions = ", ".join("@" + v for v in sorted(held)) or "no version"
        raise SystemExit(
            f"--skill-cases {cases_id}: the repository holds {name or cases_id} at {versions}"
        )
    return held[version]


def private_cases_text(path: Path) -> tuple[object, str]:
    """A cases file held outside the repository, read by path (#3378): the cases that have to
    name a private product's own structure. The repository is public, so a path inside it is
    refused."""
    from squadops.memory.skill_replay import SkillCasesError, read_cases

    if _REPO.resolve() in path.resolve().parents:
        raise SystemExit(
            f"--private-skill-cases {path}: a private cases file is held outside the repository"
        )
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"--private-skill-cases {path}: {exc.strerror}") from exc
    try:
        return read_cases(text), text
    except SkillCasesError as exc:
        raise SystemExit(f"{path.name}: {exc}") from exc


def with_private_cases(cases, text: str, private, private_text: str) -> tuple[object, str, dict]:
    """The repository's cases with a private file's after them, the two texts as one for the
    manifest's pin, and what each private case's notes add: the file it came from and that
    file's sha256, so a private file edited under its version is a different experiment."""
    from squadops.memory.skill_replay import SkillCases

    twice = sorted({c.id for c in cases.cases} & {c.id for c in private.cases})
    if twice:
        raise SystemExit(
            f"{private.id} gives {', '.join(twice)}, which {cases.id} already holds: a case has one file"
        )
    pin = {
        "cases_file": private.id,
        "cases_file_sha256": hashlib.sha256(private_text.encode()).hexdigest(),
    }
    joined = SkillCases(f"{cases.id}+{private.name}", private.version, cases.cases + private.cases)
    return joined, text + private_text, {c.id: pin for c in private.cases}


#: A name the product's code gives an instance or passes by a literal, when its form is the
#: product's own: a prefix or a part joined by an underscore. A plain word (`HUD`, `Play`) is
#: any game's, and an invented case may say it.
_OWN_NAME = re.compile(r'(?:\.Name\s*=\s*|\(\s*)"([A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+)"')
_LITERAL = re.compile(r'"((?:[^"\\\n]|\\.){12,200})"')
_PRODUCT_SOURCE = (".luau", ".lua")
#: The file a module that is a folder is named by: its name is the folder's.
_FOLDER_MODULE = "init"
#: Where the repository's skills are, and the files of one that are text a model is shown.
_SKILLSETS = ("src", "squadops", "prompts", "skillsets")
_SKILL_TEXT = (".md", ".yaml", ".yml", ".txt", ".json", ".luau")


def _own_module(name: str) -> bool:
    """Whether a source file's name is the product's own for a module: it joins two words or
    more, by capitals (`TideRules`, `HUDController`, `ShopUI`) or an underscore (`tide_rules`).
    One word (`Dock`, `HUD`, `loader`) is any game's. It leans wide: a name wrongly counted
    only refuses a replay, loudly."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        return False
    if len([part for part in name.split("_") if part]) >= 2:
        return True
    return sum(c.isupper() for c in name) >= 2 and any(c.islower() for c in name)


def product_facts(checkout: Path) -> dict[str, frozenset[str]]:
    """What a public cases file or skill mustn't carry of the product (#3378, #3470), read from
    its checkout: its files' paths, its modules' names, the names of that form its code gives by a
    literal, and the lines of three words or more its code holds as literals."""
    paths, names, lines, modules = set(), set(), set(), set()
    for path in sorted(checkout.rglob("*")):
        relative = path.relative_to(checkout)
        if not path.is_file() or relative.parts[0].startswith("."):
            continue
        if len(relative.parts) > 1:
            paths.add(relative.as_posix())
        if path.suffix in _PRODUCT_SOURCE:
            stem = path.name.split(".")[0]
            module = relative.parent.name if stem == _FOLDER_MODULE else stem
            if _own_module(module):
                modules.add(module)
            source = path.read_text(encoding="utf-8", errors="replace")
            names.update(_OWN_NAME.findall(source))
            lines.update(line for line in _LITERAL.findall(source) if len(line.split()) >= 3)
    # The runner's own default spec command names the stack's runner path: any product's.
    paths -= set(_SPEC_ARGV)
    return {
        "path": frozenset(paths),
        "name": frozenset(names),
        "line": frozenset(lines),
        "module": frozenset(modules),
    }


def _whole(word: str, text: str) -> bool:
    """Whether ``text`` holds ``word`` itself, and not a longer name that contains it."""
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", text) is not None


def _facts_said(text: str, facts: dict[str, frozenset[str]]) -> str:
    """What ``text`` carries of the product, as counts by kind, or ``""``. Never the fact."""
    counts = {
        "path": sum(1 for p in facts["path"] if p in text),
        "name": sum(1 for n in facts["name"] if _whole(n, text)),
        "line": sum(1 for line in facts["line"] if line in text),
        "module": sum(1 for m in facts["module"] if _whole(m, text)),
    }
    return ", ".join(f"{n} of its {kind}s" for kind, n in counts.items() if n)


def product_fact_findings(cases_text: str, facts: dict[str, frozenset[str]]) -> list[str]:
    """Each case of a public cases file that carries a fact of the product, by count and kind.
    The facts themselves are never printed: the finding is read in a terminal and a log."""
    import yaml

    document = yaml.safe_load(cases_text)
    blocks = [(str(c.get("id")), json.dumps(c, sort_keys=True)) for c in document["cases"]]
    comments = "\n".join(ln for ln in cases_text.splitlines() if ln.lstrip().startswith("#"))
    findings = []
    for where, text in [*blocks, ("its comments", comments)]:
        said = _facts_said(text, facts)
        if said:
            findings.append(f"{where}: {said}")
    return findings


def skill_fact_findings(repo: Path, facts: dict[str, frozenset[str]]) -> list[str]:
    """Each file of the repository's skills that carries a fact of the product, by count and
    kind (#3470). A skill is a prompt every run of its stack reads, on any product."""
    root = repo.joinpath(*_SKILLSETS)
    findings = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in _SKILL_TEXT:
            said = _facts_said(path.read_text(encoding="utf-8", errors="replace"), facts)
            if said:
                findings.append(f"{path.relative_to(root).as_posix()}: {said}")
    return findings


def refuse_product_facts(cases_id: str, cases_text: str, checkout: Path) -> None:
    """Stop a skills replay whose public cases file names the product's own structure."""
    findings = product_fact_findings(cases_text, product_facts(checkout))
    if findings:
        raise SystemExit(
            f"--skill-cases {cases_id} carries the product's own structure, and the repository "
            f"is public: {'; '.join(findings)}. Move those cases to a file outside the "
            "repository and name it with --private-skill-cases."
        )


def refuse_product_facts_in_skills(checkout: Path) -> None:
    """Stop a skills replay when a skill of the repository names the product's own structure."""
    findings = skill_fact_findings(_REPO, product_facts(checkout))
    if findings:
        raise SystemExit(
            "the repository's skills carry the product's own structure, and the repository is "
            f"public: {'; '.join(findings)}. Write the skill's example on an invented name."
        )


def skill_plan(
    args, envelopes: list[dict], cases, cases_text: str, private_pins: dict | None = None
) -> tuple[dict, list[dict], dict]:
    """The frozen manifest, each case's envelope, and each case's notes by its envelope's id.

    A case names its captured task by type, so the capture holds exactly one envelope of it. A
    case's envelope is the capture's under an id of the case's own, since several cases may
    start from one capture."""
    from squadops.memory.replay import Arm, manifest

    by_type: dict[str, list[dict]] = defaultdict(list)
    for envelope in envelopes:
        by_type[envelope["task_type"]].append(envelope)
    case_envelopes, notes = [], {}
    for case in cases.cases:
        found = by_type.get(case.task_type, [])
        if len(found) != 1:
            raise SystemExit(
                f"case {case.id}: the capture holds {len(found)} envelopes of {case.task_type}, "
                "and a case starts from exactly one"
            )
        envelope = {**found[0], "envelope_id": f"{found[0]['envelope_id']}#{case.id}"}
        case_envelopes.append(envelope)
        notes[envelope["envelope_id"]] = {**case.notes(), **(private_pins or {}).get(case.id, {})}
    frozen = manifest(
        experiment_id=args.experiment,
        created_at=datetime.now(UTC),
        envelopes=case_envelopes,
        arms=[Arm.BASELINE, Arm.SKILLS],
        generations=args.generations,
        seed=args.seed,
        lessons=[],
        static_guidance="",
        rubric=f"skill-cases.{cases.id}",
        rubric_text=cases_text,
        framework_git_sha=args.framework_git_sha,
        case_notes=notes,
    )
    return frozen.to_dict(), case_envelopes, notes


def under_test(envelope: dict) -> list[dict]:
    """The files a captured test task was written against: its ``implementation_artifacts``, with
    the bodies its inputs hold. The product's checkout is at the pin, before the run's own change,
    so a spec for that change needs them laid over it. A named file the inputs don't hold is
    refused: the spec would fail on the product for want of it and read as the skill's failure."""
    inputs = envelope.get("inputs") or {}
    held = inputs.get("artifact_contents") or {}
    files = []
    for name in inputs.get("implementation_artifacts") or ():
        if not isinstance(held.get(name), str):
            raise SystemExit(
                f"{envelope['envelope_id']}: the task tests {name}, and its inputs hold no body "
                "for it"
            )
        files.append({"name": name, "content": held[name]})
    return files


def product_files(artifacts: list[dict]) -> list[dict]:
    """The emitted files a product's tree holds: every one but a client spec, which is written
    for the framework's runner and laid into no tree (SIP-0118 R5.19). The product's runner would
    load one from ``tests/`` and fail it on globals it doesn't have."""
    from squadops.cycles.luau_client_spec import is_client_spec_file

    return [a for a in artifacts if not is_client_spec_file(str(a.get("name") or ""))]


def client_specs(artifacts: list[dict]) -> list[dict]:
    """The emitted client specs, known by name as the test task's handler knows them."""
    from squadops.cycles.luau_client_spec import is_client_spec_file

    return [a for a in artifacts if is_client_spec_file(str(a.get("name") or ""))]


def _lay(checkout: Path, tree: Path, layers: list[dict]) -> None:
    """A copy of ``checkout`` at ``tree`` with ``layers`` written over it, in order."""
    shutil.copytree(checkout, tree, ignore=shutil.ignore_patterns(".git"), symlinks=True)
    for artifact in layers:
        relative = PurePosixPath(str(artifact["name"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise SystemExit(f"an emitted file's path leaves the product: {relative}")
        target = tree / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(artifact["content"]), encoding="utf-8")


def client_spec_readings(
    checkout: Path,
    artifacts: list[dict],
    *,
    beneath: tuple[dict, ...] | list[dict] = (),
) -> dict:
    """The emitted client specs' results on the framework's own runner (SIP-0118 R5.18):
    ``{"emitted", "passed", "failed", "discrimination"}``.

    A client spec is run from outside the product and never written into it. The tree it reads
    is a copy of ``checkout`` with the suite's own emitted files laid over it, and with
    ``beneath`` (the files the task was written against, ``under_test``) for the built change.
    - ``passed`` and ``failed``: every emitted client spec run together on the built change, by
      test id, as the framework's ``luau`` reader reads the runner.
    - ``discrimination``: each spec run alone before the change and on it, judged by the
      Campaign's own rule (``discrimination_on_runner``), by the spec's emitted path.

    A run the box didn't give (no Lune, a runner that timed out or ended without its summary) is
    ``not_run`` with its reason, for the whole reading and for a spec: nothing was run, so the
    judge holds the answer to nothing, as it does a suite with no checkout. What the answer's own
    files caused (a path the runner's lines can't carry, output the reader can't read) is a
    failure with its reason. No client spec emitted reads empty, for the judge to say."""
    import asyncio

    from adapters.remote_execution.game_dev_roblox_studio import client_specs as provider
    from squadops.campaigns.acceptance import discrimination_on_runner
    from squadops.cycles.luau_client_spec import (
        ClientSpec,
        ClientSpecRunner,
        ScriptPlacement,
        run_client_specs,
    )
    from squadops.cycles.luau_compile_check import LuneFailed, LuneUnavailable
    from squadops.memory.skill_replay import NOT_RUN
    from squadops.sandbox.findings import LUAU, read

    emitted = client_specs(artifacts)
    names = [str(a["name"]) for a in emitted]
    if not emitted:
        return {"emitted": [], "passed": [], "failed": [], "discrimination": {}}
    runner = ClientSpecRunner(provider.RUNNER_PROGRAM, provider.NAMED_BY)
    suite = product_files(artifacts)

    def reading(layers: list[dict], specs: list[dict]):
        """``(reading, "", "")`` of ``specs`` on the product under ``layers``. Where none came:
        ``(None, finding, "")`` when the answer's own files are why (a name the runner's lines
        can't carry, output the reader can't read), and ``(None, "", not_run)`` when the box is
        (no Lune, a runner that timed out or ended without its summary)."""
        with tempfile.TemporaryDirectory() as scratch:
            tree = Path(scratch) / "product"
            _lay(checkout, tree, layers)
            source = {
                path.relative_to(tree).as_posix(): path.read_text(
                    encoding="utf-8", errors="replace"
                )
                for path in sorted((tree / "src").rglob("*"))
                if path.is_file()
            }
            held = Path(scratch) / "specs"
            held.mkdir()
            files = []
            for n, spec in enumerate(specs):
                # Outside the tree, each in a directory of its own, and named by its emitted
                # path: two specs of one file name in two directories are told apart.
                file = held / str(n) / PurePosixPath(str(spec["name"])).name
                file.parent.mkdir()
                file.write_text(str(spec["content"]), encoding="utf-8")
                files.append(ClientSpec(str(spec["name"]), file))
            try:
                run = asyncio.run(
                    run_client_specs(
                        runner,
                        tree,
                        [ScriptPlacement(*p) for p in provider.placements(source)],
                        files,
                    )
                )
            except ValueError as exc:
                return None, f"the client specs can't be run as emitted: {exc}", ""
            except (LuneFailed, LuneUnavailable) as exc:
                return None, "", f"the client-spec runner gave no reading: {exc}"
        found = read(LUAU, run.stdout, run.stderr, run.exit_code)
        if not found.readable:
            return None, f"unreadable: {found.reason}", ""
        return found, "", ""

    change = [*beneath, *suite]
    together, finding, not_run = reading(change, emitted)
    result: dict = {
        "emitted": names,
        "passed": sorted(together.passing or ()) if together else [],
        "failed": sorted(together.counts) if together else [finding] if finding else [],
        "discrimination": {},
    }
    if not_run:
        result[NOT_RUN] = not_run
    for spec in emitted:
        before, _, before_not_run = reading(suite, [spec])
        after, _, after_not_run = reading(change, [spec])
        unrun = before_not_run or after_not_run
        result["discrimination"][str(spec["name"])] = (
            f"{NOT_RUN}: {unrun}"
            if unrun
            else str(discrimination_on_runner(str(spec["name"]), LUAU, before, after).reason)
        )
    return result


def run_specs(
    checkout: Path,
    artifacts: list[dict],
    argv: tuple[str, ...],
    *,
    beneath: tuple[dict, ...] | list[dict] = (),
) -> dict:
    """The emitted spec files' results on the product: ``{"passed", "failed"}`` by test id, as the
    framework's ``luau`` reader reads the product's own runner.

    ``beneath`` (the files the task was written against, ``under_test``) and then the emitted
    files are laid over a copy of ``checkout``, and ``argv`` is run there. Only the emitted specs'
    own tests are counted: the product's other specs ran before the change and are no evidence
    about it. A run the reader can't read fails, with the reader's reason."""
    from squadops.sandbox.findings import LUAU, read

    artifacts = product_files(artifacts)
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch) / "product"
        shutil.copytree(checkout, tree, ignore=shutil.ignore_patterns(".git"), symlinks=True)
        emitted = []
        for laid, counted in ((beneath, False), (artifacts, True)):
            for artifact in laid:
                relative = PurePosixPath(str(artifact["name"]))
                if relative.is_absolute() or ".." in relative.parts:
                    raise SystemExit(f"an emitted file's path leaves the product: {relative}")
                target = tree / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(artifact["content"]), encoding="utf-8")
                if counted and relative.name.endswith(".spec.luau"):
                    emitted.append(relative.name)
        if not emitted:
            return {"passed": [], "failed": ["no emitted file is a *.spec.luau spec"]}
        try:
            done = subprocess.run(
                list(argv),
                cwd=tree,
                capture_output=True,
                text=True,
                timeout=_SPEC_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"passed": [], "failed": [f"the runner did not run: {exc}"]}
    reading = read(LUAU, done.stdout, done.stderr, done.returncode)
    if not reading.readable:
        return {"passed": [], "failed": [f"unreadable: {reading.reason}"]}

    def mine(test_id: str) -> bool:
        # A pass is ``<file> > <name>``; a failure's key leads with ``FAILED`` or ``ERROR``.
        return PurePosixPath(test_id.split(" > ")[0].split(" ")[-1]).name in emitted

    return {
        "passed": sorted(i for i in reading.passing or () if mine(i)),
        "failed": sorted(k for k in reading.counts if mine(k)),
    }


def spec_discrimination(
    checkout: Path,
    artifacts: list[dict],
    argv: tuple[str, ...],
    *,
    beneath: tuple[dict, ...] | list[dict] = (),
) -> dict:
    """Whether each emitted spec proves the change it was written for, by the Campaign's own rule
    (``discrimination_on_runner``, SIP-0109 §24ci (a)): ``{<spec's path>: <reason>}``, where the
    reason is ``discriminates`` or why it doesn't.

    Each spec is run alone, as the runner runs one file (its path after ``argv``): on the product
    as checked out, where one of its tests must fail for a reason of its own, and again with the
    files its task was written against laid beneath (``under_test``), where that test must pass.
    A spec that can't load on the product before the change reads ``only_setup_failures``
    (SIP-0109 §24ec). A run that didn't happen reads ``not_run``."""
    from squadops.campaigns.acceptance import discrimination_on_runner
    from squadops.sandbox.findings import LUAU, read

    def reading(layers: list[dict], spec: str):
        with tempfile.TemporaryDirectory() as scratch:
            tree = Path(scratch) / "product"
            shutil.copytree(checkout, tree, ignore=shutil.ignore_patterns(".git"), symlinks=True)
            for artifact in layers:
                relative = PurePosixPath(str(artifact["name"]))
                if relative.is_absolute() or ".." in relative.parts:
                    raise SystemExit(f"an emitted file's path leaves the product: {relative}")
                target = tree / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(artifact["content"]), encoding="utf-8")
            try:
                done = subprocess.run(
                    [*argv, spec],
                    cwd=tree,
                    capture_output=True,
                    text=True,
                    timeout=_SPEC_TIMEOUT_SECONDS,
                )
            except (OSError, subprocess.TimeoutExpired):
                return None
        return read(LUAU, done.stdout, done.stderr, done.returncode)

    found = {}
    artifacts = product_files(artifacts)
    for artifact in artifacts:
        spec = str(artifact["name"])
        if not spec.endswith(".spec.luau"):
            continue
        before = reading(list(artifacts), spec)
        after = reading([*beneath, *artifacts], spec)
        found[spec] = str(discrimination_on_runner(spec, LUAU, before, after).reason)
    return found


_SETS_ATTRIBUTE = re.compile(r'SetAttribute\(\s*"([A-Za-z_][A-Za-z0-9_]*)"')


def baseline_attribute_names(checkout: Path) -> frozenset[str]:
    """Every attribute name the product's own code sets by a literal name (``SetAttribute("X",
    …)``), read from its checkout. The names stay out of the cases file: a product's code is its
    repository's (SIP-0116 §17y). A name set from a variable isn't read."""
    names: set[str] = set()
    for path in sorted((checkout / "src").rglob("*.luau")):
        names.update(_SETS_ATTRIBUTE.findall(path.read_text(encoding="utf-8", errors="replace")))
    return frozenset(names)


def judge_records(
    records: list[dict], notes: dict, specs_for, baseline_attributes=None
) -> list[dict]:
    """Each authoring record's judgement. The skills arm is held to its case's expectation; the
    baseline is recorded for contrast and held to nothing, since it was handed no skill.
    ``specs_for(record)`` runs a record's emitted specs, or is ``None`` when no product checkout
    was given; ``baseline_attributes`` are the checkout's attribute names, or ``None``."""
    from squadops.memory.replay import Arm
    from squadops.memory.skill_replay import judge

    judged = []
    for record in records:
        if record.get("record") != "authoring":
            continue
        expect = notes[record["envelope_id"]]["expect"]
        row = {
            "case": record["case"],
            "arm": record["arm"],
            "generation": record["generation"],
            "success": record["success"],
            "skill_stop": record.get("skill_stop"),
            "left_to_the_product_runner": bool(record.get("left_to_the_product_runner")),
        }
        if record["arm"] == Arm.SKILLS.value:
            handed_off = bool(record.get("left_to_the_product_runner"))
            # #3150: a suite left to the product's runner is run there, as a successful one is.
            # Its acceptance is that runner's reading, so the reading is wanted for it too.
            wants_specs = specs_for is not None and bool(
                expect.get("specs_pass")
                or expect.get("discriminates")
                or expect.get("client_specs_pass")
                or expect.get("client_specs_discriminate")
                or (expect.get("accepted") and handed_off)
            )
            specs = specs_for(record) if wants_specs and (record["success"] or handed_off) else None
            row.update(judge(expect, record, specs=specs, baseline_attributes=baseline_attributes))
            if specs is not None:
                row["specs"] = specs
        judged.append(row)
    return judged


def _judge_and_report(args, cases, case_envelopes, records, notes, directory) -> None:
    """Judge each authoring record against its case, write ``judged.jsonl``, and print each
    case's line. With a product checkout the emitted specs are run on it first."""
    from squadops.memory.skill_replay import MET

    specs_for = None
    if args.product_checkout:
        argv = tuple(args.spec_argv)
        beneath = {e["envelope_id"]: under_test(e) for e in case_envelopes}

        def specs_for(record: dict) -> dict:
            laid = beneath[record["envelope_id"]]
            return {
                **run_specs(args.product_checkout, record["artifacts"], argv, beneath=laid),
                "discrimination": spec_discrimination(
                    args.product_checkout, record["artifacts"], argv, beneath=laid
                ),
                "client": client_spec_readings(
                    args.product_checkout, record["artifacts"], beneath=laid
                ),
            }

    attributes = (
        baseline_attribute_names(Path(args.product_checkout)) if args.product_checkout else None
    )
    judged = judge_records(records, notes, specs_for, attributes)
    with (directory / "judged.jsonl").open("w") as out:
        for row in judged:
            out.write(json.dumps(row) + "\n")
    for case in cases.cases:
        skills = [j for j in judged if j["case"] == case.id and j["arm"] == "skills"]
        base = [j for j in judged if j["case"] == case.id and j["arm"] == "baseline"]
        verdicts = [j["verdict"] for j in skills]
        print(
            f"  {case.id}: skills arm met {verdicts.count(MET)} of {len(skills)} "
            f"({', '.join(verdicts) or 'none authored'}); baseline accepted "
            f"{sum(bool(j['success']) for j in base)} of {len(base)}"
            + (
                f", and left {sum(j['left_to_the_product_runner'] for j in base)} to the "
                "product's runner"
                if any(j["left_to_the_product_runner"] for j in base)
                else ""
            )
        )
        for j in skills:
            for finding in j["findings"]:
                print(f"    generation {j['generation']}: {finding}")


def _skills_main(args, envelopes: list[dict], containers: dict[str, str]) -> int:
    from squadops.memory.replay import Arm, schedule

    cases, text = skill_cases_text(args.skill_cases)
    if args.product_checkout:
        refuse_product_facts(args.skill_cases, text, args.product_checkout)
        refuse_product_facts_in_skills(args.product_checkout)
    private_pins = None
    if args.private_skill_cases:
        private, private_text = private_cases_text(args.private_skill_cases)
        cases, text, private_pins = with_private_cases(cases, text, private, private_text)
    frozen, case_envelopes, notes = skill_plan(args, envelopes, cases, text, private_pins)
    directory = _REPO / "var" / "replays" / args.experiment
    _freeze(directory, frozen, validity_only=args.validity_only)
    order = schedule(
        [e["envelope_id"] for e in case_envelopes],
        [Arm(a) for a in frozen["arms"]],
        args.generations,
        args.seed,
    )
    records = []
    for role, container in sorted(containers.items()):
        mine = [e for e in case_envelopes if e["role"] == role]
        ids = {e["envelope_id"] for e in mine}
        if not mine:
            continue
        records.extend(
            _run_in(
                container,
                {
                    "experiment_id": args.experiment,
                    "cases": mine,
                    "arms": frozen["arms"],
                    "skill_cases": {k: v for k, v in notes.items() if k in ids},
                    "schedule": [[c, a.value, g] for c, a, g in order if c in ids],
                    "validity_only": args.validity_only,
                },
            )
        )
    name = "validity.jsonl" if args.validity_only else "results.jsonl"
    with (directory / name).open("w") as out:
        for record in records:
            out.write(json.dumps(record) + "\n")
    checks = [r for r in records if r["record"] == "validity"]
    print(f"{args.experiment}: {sum(r['valid'] for r in checks)} of {len(checks)} cases valid")
    for r in checks:
        if r["valid"]:
            sizes = r["prompt_chars"]
            taken = ", ".join(r.get("equipment_taken_out") or [])
            print(
                f"  {r['case']}: valid; capture checked={r['capture_checked']}; prompt "
                f"{sizes['baseline']:,} characters, {sizes['skills']:,} with its skills"
                + (f"; baseline: {r['baseline']} ({taken})" if taken else "")
            )
        else:
            print(f"  {r['case']}: NOT VALID: {r.get('reason') or 'its prompts do not line up'}")
    if not args.validity_only:
        _judge_and_report(args, cases, case_envelopes, records, notes, directory)
    print(f"records: {directory}")
    return 0 if all(r["valid"] for r in checks) else 1


def _freeze(directory: Path, frozen: dict, *, validity_only: bool = False) -> None:
    """Write the manifest, or refuse a named experiment whose inputs changed (§0.12).

    A validity-only pass makes no model call and authors nothing, so it has no run to freeze and
    is held to no earlier one (#3148): the run that follows freezes its own manifest. Frozen, the
    pass's generations and seed refused that run for differing from a pass that never used them."""
    directory.mkdir(parents=True, exist_ok=True)
    if validity_only:
        return
    path = directory / "manifest.json"
    if path.exists():
        held = json.loads(path.read_text())
        mine = {k: v for k, v in frozen.items() if k != "created_at"}
        if {k: v for k, v in held.items() if k != "created_at"} != mine:
            raise SystemExit(
                f"{path}: this experiment's manifest is frozen and differs; name a new experiment"
            )
        return
    path.write_text(json.dumps(frozen, indent=2, sort_keys=True))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--envelope", action="append", default=[])
    ap.add_argument("--run")
    ap.add_argument("--task-type")
    ap.add_argument("--lessons", type=Path)
    ap.add_argument("--static-guidance", type=Path)
    ap.add_argument("--generations", type=int, default=1)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--rubric")
    ap.add_argument("--validity-only", action="store_true")
    ap.add_argument("--skill-cases", help="a skills replay's cases, as <name>@<version>")
    ap.add_argument(
        "--private-skill-cases",
        type=Path,
        help="a cases file outside the repository, run after --skill-cases' own (#3378)",
    )
    ap.add_argument("--product-checkout", type=Path)
    ap.add_argument("--spec-argv", nargs="+", default=list(_SPEC_ARGV))
    args = ap.parse_args()
    if not args.envelope and not args.run:
        ap.error("name the cases: --envelope, or --run")
    if args.skill_cases and (args.lessons or args.static_guidance or args.rubric):
        ap.error("--skill-cases is its own experiment: no --lessons, --static-guidance or --rubric")
    if args.private_skill_cases and not args.skill_cases:
        ap.error("--private-skill-cases adds to --skill-cases: name the repository's cases too")
    if not args.skill_cases and not args.rubric:
        ap.error("--rubric is required")
    if args.product_checkout and not args.product_checkout.is_dir():
        ap.error(f"--product-checkout {args.product_checkout} is not a directory")

    from squadops.memory.replay import Arm, schedule

    envelopes = _envelopes(args)
    if not envelopes:
        print("no envelopes match")
        return 1
    containers = {role: _container_for(role) for role in {e["role"] for e in envelopes}}
    args.framework_git_sha = _framework_sha(next(iter(containers.values())))
    if args.skill_cases:
        return _skills_main(args, envelopes, containers)
    lessons = _lessons(args.lessons)
    frozen, case_lessons = plan(args, envelopes, lessons)
    directory = _REPO / "var" / "replays" / args.experiment
    _freeze(directory, frozen, validity_only=args.validity_only)
    order = schedule(
        [e["envelope_id"] for e in envelopes],
        [Arm(a) for a in frozen["arms"]],
        args.generations,
        args.seed,
    )
    records = []
    for role, container in sorted(containers.items()):
        cases = [e for e in envelopes if e["role"] == role]
        ids = {e["envelope_id"] for e in cases}
        records.extend(
            _run_in(
                container,
                {
                    "experiment_id": args.experiment,
                    "cases": cases,
                    "lessons": [{"revision_id": r.revision_id, "text": r.text} for r in lessons],
                    "case_lessons": {
                        k: [x["revision_id"] for x in v]
                        for k, v in case_lessons.items()
                        if k in ids
                    },
                    "static_guidance": (
                        args.static_guidance.read_text(encoding="utf-8")
                        if args.static_guidance
                        else ""
                    ),
                    "arms": frozen["arms"],
                    "schedule": [[c, a.value, g] for c, a, g in order if c in ids],
                    "validity_only": args.validity_only,
                },
            )
        )
    name = "validity.jsonl" if args.validity_only else "results.jsonl"
    with (directory / name).open("w") as out:
        for record in records:
            out.write(json.dumps(record) + "\n")
    checks = [r for r in records if r["record"] == "validity"]
    authored = [r for r in records if r["record"] == "authoring"]
    print(f"{args.experiment}: {sum(r['valid'] for r in checks)} of {len(checks)} cases valid")
    for r in checks:
        print(
            f"  {r['envelope_id']}: reproduction exact={r['baseline_exact']}, "
            f"memory arm differs only by its section={r['memory_differs_only_by_its_section']}"
        )
    for arm in frozen["arms"]:
        mine = [r for r in authored if r["arm"] == arm]
        exact = [r for r in mine if r.get("first_call_is_the_capture")]
        fidelity = f", first call is the capture in {len(exact)}" if arm == "baseline" else ""
        print(f"  {arm}: {len(mine)} authorings{fidelity}")
    print(f"records: {directory}")
    return 0 if all(r["valid"] for r in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
