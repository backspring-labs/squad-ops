"""The host's half of a deploy record (#1720): which image each running service runs.

Bug classes guarded: a service's revision guessed where its image carries no label (an
infrastructure image, or one built without the deploy script), and a Compose release's output
format read as no services at all. ``docker`` is never run: its answers are handed in.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "deploy_facts",
    Path(__file__).resolve().parents[3] / "scripts" / "dev" / "ops" / "deploy_facts.py",
)
deploy_facts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(deploy_facts)

_ROWS = [
    {"Service": "neo", "ID": "c-neo", "State": "running"},
    {"Service": "postgres", "ID": "c-pg", "State": "running"},
    {"Service": "joi", "ID": "c-joi", "State": "exited"},
]


def _docker(compose_ps: str, tensorfold: str = ""):
    """``docker`` as the box answers: compose's services, and ``ps`` for the engine run outside it."""

    def answer(*args):
        if args[:2] == ("compose", "ps"):
            return compose_ps
        if args[0] == "ps" and "name=^squadops-tensorfold$" in args:
            return tensorfold
        raise AssertionError(f"an unexpected docker call: {args}")

    return answer


@pytest.mark.parametrize(
    "printed",
    ["\n".join(json.dumps(r) for r in _ROWS), json.dumps(_ROWS)],
    ids=["one-object-per-line", "json-array"],
)
def test_the_running_services_are_read_in_either_compose_format(monkeypatch, printed):
    monkeypatch.setattr(deploy_facts, "_docker", _docker(printed))

    assert deploy_facts.running_services() == [("neo", "c-neo"), ("postgres", "c-pg")]


@pytest.mark.parametrize(
    ("ps", "engine"),
    [("c-tf\n", [("tensorfold", "c-tf")]), ("", [])],
    ids=["tensorfold-serving", "tensorfold-stopped"],
)
def test_the_engine_run_outside_compose_is_a_service_while_it_runs(monkeypatch, ps, engine):
    """#2284. Bug caught: a record of a TensorFold deploy that names no engine, because the
    engine switch starts TensorFold with ``docker run`` and compose never lists it; or a stopped
    TensorFold recorded as serving."""
    monkeypatch.setattr(deploy_facts, "_docker", _docker(json.dumps(_ROWS), ps))

    assert deploy_facts.running_services() == [("neo", "c-neo"), ("postgres", "c-pg"), *engine]


def test_each_service_carries_its_images_revision_label_or_none():
    facts = deploy_facts.facts(
        [("postgres", "c-pg"), ("neo", "c-neo"), ("langfuse", "c-lf")],
        {"c-neo": "sha256:neo", "c-pg": "sha256:pg", "c-lf": "sha256:lf"},
        {
            "sha256:neo": {deploy_facts.REVISION_LABEL: "7acc2bc1-dirty", "squadops.role": "dev"},
            "sha256:pg": None,  # `docker image inspect` prints null for an image with no labels
            "sha256:lf": {"maintainer": "upstream"},
        },
        "rebuild_and_deploy.sh agents neo",
        "",
    )

    assert facts == {
        "recorded_by": "rebuild_and_deploy.sh agents neo",
        "source_revision": None,
        "services": [
            {"service": "langfuse", "image_id": "sha256:lf", "revision": None},
            {"service": "neo", "image_id": "sha256:neo", "revision": "7acc2bc1-dirty"},
            {"service": "postgres", "image_id": "sha256:pg", "revision": None},
        ],
    }


def test_no_running_service_is_a_refusal_not_an_empty_record(monkeypatch, capsys):
    monkeypatch.setattr(deploy_facts, "running_services", lambda: [])

    assert deploy_facts.main(["deploy_facts.py", "probe", "abc"]) == 1
    assert "no running services" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("containers", "expected"),
    [
        (
            {"neo": "c-neo", "tensorfold": "c-tf"},
            {
                "engine": "tensorfold",
                "image": "squadops-tensorfold:0.6.6-cb2ebf05",
                "image_id": "sha256:tf",
                "args": ["serve", "/cache/ckpt", "--parallel", "2"],
            },
        ),
        ({"neo": "c-neo"}, None),
    ],
    ids=["tensorfold-serving", "no-switched-engine"],
)
def test_the_engines_image_and_whole_command_line_are_read_from_its_container(
    monkeypatch, containers, expected
):
    """#3340. Bug caught: the engine recorded by its image alone, which production's two recipes
    share, so a record couldn't say whether `--parallel 2` was serving."""
    inspected = [
        {
            "Config": {"Image": "squadops-tensorfold:0.6.6-cb2ebf05"},
            "Image": "sha256:tf",
            "Args": ["serve", "/cache/ckpt", "--parallel", "2"],
        }
    ]
    asked: list[tuple] = []

    def docker(*args):
        asked.append(args)
        assert args == ("inspect", "c-tf")
        return json.dumps(inspected)

    monkeypatch.setattr(deploy_facts, "_docker", docker)

    assert deploy_facts.engine_facts(containers) == expected
    assert len(asked) == (1 if expected else 0)
