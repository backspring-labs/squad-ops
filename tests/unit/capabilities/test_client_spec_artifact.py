"""A client spec in a qa emission is stored under its own type and is no file of the suite
(SIP-0118 R5.19).

A client spec is written for the framework's own runner. Typed as a test it would be run with
the suite, where the product's runner has no globals for it, and delivered into the product.
Entered at the handlers a live cycle calls.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from squadops.cycles.luau_client_spec import is_client_spec_file
from squadops.cycles.models import ArtifactType
from tests.unit.campaigns.test_proposed_behaviours import _SUITE, _qa_run

_NAME = "tests/Kettle.client.spec.luau"
_CLIENT_SPEC = (
    f'\n```luau:{_NAME}\ntest("the kettle whistles", function()\n    check.equal(1, 1)\nend)\n```\n'
)


async def test_a_qa_emissions_client_spec_is_stored_as_one_and_never_run_with_the_suite(
    monkeypatch,
):
    """Bugs caught: the client spec typed as a test, so the suite's run holds it; or dropped, so
    nothing is stored for a later reading."""
    from squadops.capabilities.handlers import test_runner

    result, _ = await _qa_run(monkeypatch, _SUITE + _CLIENT_SPEC)

    by_name = {a["name"]: a for a in result.outputs["artifacts"]}
    assert by_name[_NAME]["type"] == ArtifactType.CLIENT_SPEC
    assert "the kettle whistles" in by_name[_NAME]["content"]
    assert by_name["backend/tests/criteria/test_C1.py"]["type"] == "test"
    ran = test_runner.run_generated_tests.await_args
    handed = [*ran.args, *ran.kwargs.values()]
    laid = sorted(
        f.get("path") or f.get("filename")
        for files in handed
        if isinstance(files, list)
        for f in files
    )
    assert laid == ["backend/tests/criteria/test_C1.py"]


async def test_the_verdict_is_the_same_with_a_client_spec_and_without(monkeypatch):
    """Part one reports and decides nothing. Bug caught: a client spec failing, or passing, the
    task that wrote it (a stub check, a typed check bound to its file, a count of test files)."""
    with_one, _ = await _qa_run(monkeypatch, _SUITE + _CLIENT_SPEC)
    without, _ = await _qa_run(monkeypatch, _SUITE)

    assert with_one.success == without.success is True
    assert [c.get("check") for c in with_one.evidence.metadata.get("validation_checks", [])] == [
        c.get("check") for c in without.evidence.metadata.get("validation_checks", [])
    ]


async def test_a_qa_repair_isnt_given_a_client_spec_to_write_and_one_it_emits_reaches_no_tree():
    """Bug caught: a repair's client spec typed as a test by the repair's own extraction, then
    overlaid on the verifier's tree and run with the suite."""
    from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
    from squadops.capabilities.handlers.impl.repair_handlers import QATestRepairHandler
    from squadops.prompts.renderer import RequestTemplateRenderer
    from tests.unit.campaigns.test_increment_test_scope import _PROMPTS

    ctx = MagicMock()
    ctx.role_id = "qa"
    ctx.task_id = "repair-run_i-00-qa.test_repair"
    ctx.correlation_context = None
    ctx.ports.llm.chat_stream_with_usage = AsyncMock(
        return_value=MagicMock(
            content=_SUITE + _CLIENT_SPEC,
            prompt_tokens=1,
            completion_tokens=1,
            reasoning_tokens=None,
        )
    )
    ctx.ports.llm.default_model = "m"
    ctx.ports.llm_observability = None
    ctx.ports.prompt_service.get_system_prompt.return_value = MagicMock(
        content="system", assembly_hash="h"
    )
    ctx.ports.request_renderer = RequestTemplateRenderer(
        FilesystemPromptAssetAdapter(_PROMPTS / "fragments", _PROMPTS / "request_templates")
    )
    scope = {"criteria": [], "frozen": [{"criterion_id": "T1", "statement": "by date"}]}

    result = await QATestRepairHandler().handle(
        ctx,
        {
            "prd": "Runs",
            "failed_task_type": "qa.test",
            "expected_artifacts": ["backend/tests/criteria/test_C1.py"],
            "increment_test_scope": scope,
        },
    )

    assert [a["name"] for a in result.outputs["artifacts"]] == ["backend/tests/criteria/test_C1.py"]
    assert result.outputs["client_specs_ignored"] == [_NAME]


@pytest.mark.parametrize(
    ("name", "is_one"),
    [
        ("tests/Kettle.client.spec.luau", True),
        ("Kettle.client.spec.luau", True),
        ("tests/Kettle.spec.luau", False),
        ("tests/.client.spec.luau", False),
        ("tests/Kettle.client.spec.luau.bak", False),
        ("tests/Kettle.client.luau", False),
    ],
)
def test_a_client_spec_is_known_by_its_name(name, is_one):
    """Bug caught: the product's own specs, or a file that is only the suffix, taken for one."""
    assert is_client_spec_file(name) is is_one
