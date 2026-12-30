"""Unit tests for build handlers (SIP-Enhanced-Agent-Build-Capabilities).

Tests DevelopmentDevelopHandler and QATestHandler in
``squadops.capabilities.handlers.cycle_tasks``.

Part of Phase 1.
"""

from __future__ import annotations

from datetime import UTC
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from squadops.bootstrap.handlers import HANDLER_CONFIGS
from squadops.capabilities.handlers.base import HandlerEvidence
from squadops.capabilities.handlers.cycle_tasks import (
    DevelopmentDevelopHandler,
    QATestHandler,
    _classify_file,
    _is_test_file,
)
from squadops.capabilities.handlers.test_runner import RunTestsResult
from squadops.capabilities.qa_prompt_contents import package_scoped
from squadops.llm.exceptions import LLMConnectionError
from squadops.llm.models import ChatMessage

_MOCK_TEST_RESULT_PASSED = RunTestsResult(
    executed=True,
    exit_code=0,
    stdout="1 passed",
    stderr="",
    test_file_count=2,
    source_file_count=2,
)

_MOCK_TEST_RESULT_FAILED = RunTestsResult(
    executed=True,
    exit_code=1,
    stdout="1 failed",
    stderr="AssertionError",
    test_file_count=2,
    source_file_count=2,
)

_MOCK_TEST_RESULT_NOT_RUN = RunTestsResult(
    executed=False,
    error="no test files provided",
    test_file_count=0,
    source_file_count=0,
)

_RUN_TESTS_PATH = "squadops.capabilities.handlers.test_runner.run_generated_tests"

pytestmark = [pytest.mark.domain_capabilities]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

LLM_MULTI_FILE_RESPONSE = (
    "Here are the source files:\n\n"
    "```python:src/main.py\n"
    "def main():\n"
    "    print('Hello from SquadOps!')\n"
    "```\n\n"
    "```python:src/utils.py\n"
    "def helper():\n"
    "    return 42\n"
    "```\n"
)

LLM_SINGLE_FILE_RESPONSE = "```python:app.py\nprint('hello')\n```\n"

LLM_NO_FENCES_RESPONSE = (
    "I have generated the code but forgot to use fenced blocks.\ndef main(): pass\n"
)

LLM_TEST_FILE_RESPONSE = (
    "```python:tests/test_main.py\n"
    "def test_main():\n"
    "    assert True\n"
    "```\n\n"
    "```python:tests/test_utils.py\n"
    "def test_helper():\n"
    "    from src.utils import helper\n"
    "    assert helper() == 42\n"
    "```\n"
)


@pytest.fixture()
def mock_context():
    """Return a MagicMock with llm.chat_stream_with_usage and prompt_service stubbed."""
    ctx = MagicMock()
    _llm_mock = AsyncMock(
        return_value=ChatMessage(role="assistant", content=LLM_MULTI_FILE_RESPONSE),
    )
    ctx.ports.llm.chat = _llm_mock
    ctx.ports.llm.chat_stream_with_usage = _llm_mock
    ctx.ports.llm.default_model = "test-model"
    assembled = MagicMock()
    assembled.content = "You are a dev agent."
    ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)
    # No LangFuse by default
    ctx.ports.llm_observability = None
    ctx.ports.request_renderer = None
    ctx.correlation_context = None
    return ctx


@pytest.fixture()
def build_inputs():
    """Standard inputs for build handlers."""
    return {
        "prd": "Build a CLI tool that prints hello world.",
        "artifact_contents": {
            "implementation_plan.md": "# Plan\n\n1. Create main.py\n2. Add hello function",
            "strategy_analysis.md": "# Strategy\n\nSimple CLI approach.",
        },
    }


@pytest.fixture()
def qa_inputs():
    """Standard inputs for QA build handler."""
    return {
        "prd": "Build a CLI tool that prints hello world.",
        "artifact_contents": {
            "validation_plan.md": "# Test Plan\n\n1. Test main function",
            "src/main.py": "def main():\n    print('hello')",
            "src/utils.py": "def helper():\n    return 42",
        },
    }


# ---------------------------------------------------------------------------
# DevelopmentDevelopHandler
# ---------------------------------------------------------------------------


class TestDevBuildMultiFile:
    async def test_dev_build_multi_file(self, mock_context, build_inputs):
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        artifacts = result.outputs["artifacts"]
        assert len(artifacts) == 2
        assert artifacts[0]["name"] == "src/main.py"
        assert artifacts[0]["type"] == "source"
        assert artifacts[0]["media_type"] == "text/x-python"
        assert artifacts[1]["name"] == "src/utils.py"

    async def test_dev_build_single_file(self, mock_context, build_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_SINGLE_FILE_RESPONSE),
        )
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        assert len(result.outputs["artifacts"]) == 1
        assert result.outputs["artifacts"][0]["name"] == "app.py"

    async def test_dev_build_summary(self, mock_context, build_inputs):
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert "[dev]" in result.outputs["summary"]
        assert result.outputs["role"] == "dev"


class TestDevSuccessEvidence:
    """#597: a PASSING dev task must carry ``validation_result`` in outputs so
    ``normalize_task_checks`` records its rows — including bind-mode
    ``criterion_id``s — into the run ledger. It was failure-branch-only, so
    contract criteria bound exclusively to dev tasks could never be credited:
    pf-38's green roll reported 3/6 criteria verified where 6/6 had passing
    evidence (the qa handler has always populated it on success)."""

    def _focused_inputs(self, build_inputs):
        return {
            **build_inputs,
            "subtask_focus": "Backend source",
            "subtask_description": "d",
            "subtask_index": 0,
            "expected_artifacts": ["src/main.py", "src/utils.py"],
            "acceptance_criteria": [],
            # The request profile declares the self-evaluation depth (SIP-0086 §12a).
            "resolved_config": {"output_validation": True, "max_self_eval_passes": 1},
        }

    async def test_passing_focused_task_outputs_carry_validation_result(
        self, mock_context, build_inputs
    ):
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, self._focused_inputs(build_inputs))

        assert result.success is True
        vr = result.outputs["validation_result"]
        assert vr["passed"] is True
        assert any(c["check"] == "expected_artifacts" for c in vr["checks"])

    async def test_passing_task_evidence_is_recordable(self, mock_context, build_inputs):
        """The downstream contract: normalize_task_checks must yield rows for a
        passing dev task — an empty list is exactly the #597 under-count."""
        from squadops.cycles.verification_normalize import normalize_task_checks

        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, self._focused_inputs(build_inputs))

        rows = normalize_task_checks(result.outputs, subject="task-m000")
        assert rows, "passing dev task produced no recordable evidence"
        assert all(r.subject == "task-m000" for r in rows)

    async def test_failing_task_still_carries_validation_result(self, mock_context, build_inputs):
        """Regression guard: moving the assignment must not strip the failure
        branch — correction failure_evidence is built from these outputs."""
        from squadops.cycles.task_outcome import TaskOutcome

        inputs = self._focused_inputs(build_inputs)
        inputs["expected_artifacts"] = ["src/main.py", "src/missing.py"]
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, inputs)

        assert result.success is False
        assert result.outputs["outcome_class"] == TaskOutcome.SEMANTIC_FAILURE
        vr = result.outputs["validation_result"]
        assert vr["passed"] is False
        ea = next(c for c in vr["checks"] if c["check"] == "expected_artifacts")
        assert ea["missing"] == ["src/missing.py"]


class TestDevBuildParseFailure:
    async def test_dev_build_parse_failure_returns_failed(self, mock_context, build_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_NO_FENCES_RESPONSE),
        )
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is False
        assert "No valid fenced code blocks found" in result.error
        # Raw response preserved in build_warnings.md artifact
        artifacts = result.outputs.get("artifacts", [])
        assert len(artifacts) == 1
        assert artifacts[0]["name"] == "build_warnings.md"
        # #566: machine-readable marker for the executor's aimed retry and the
        # correction loop's locus classifier.
        marker = result.outputs["emission_failure"]
        assert marker["reason"] == "no_fenced_blocks"
        assert marker["response_chars"] == len(LLM_NO_FENCES_RESPONSE)
        # #998: content came back with no path-addressed fence — the format, not the
        # budget, is the defect, and the marker must say so.
        assert marker["signature"] == "unextractable"


class TestDevBuildLLMError:
    async def test_dev_build_llm_error(self, mock_context, build_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            side_effect=LLMConnectionError("timeout")
        )
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is False
        assert "timeout" in result.error


class TestDevBuildValidation:
    def test_missing_prd(self):
        handler = DevelopmentDevelopHandler()
        errors = handler.validate_inputs({"artifact_contents": {}})
        assert "'prd' is required" in errors

    def test_missing_artifact_contents_and_vault(self):
        handler = DevelopmentDevelopHandler()
        errors = handler.validate_inputs({"prd": "something"})
        assert any("artifact_contents" in e for e in errors)

    def test_valid_inputs(self):
        handler = DevelopmentDevelopHandler()
        errors = handler.validate_inputs(
            {
                "prd": "something",
                "artifact_contents": {"plan.md": "content"},
            }
        )
        assert errors == []


class TestDevBuildEvidence:
    async def test_evidence_present(self, mock_context, build_inputs):
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert isinstance(result._evidence, HandlerEvidence)
        assert result.evidence.task_type == "development.develop"
        assert result.evidence.handler_name == "development_develop_handler"
        assert result.evidence.duration_ms >= 0


class TestDevBuildPromptContent:
    async def test_prompt_includes_plan_artifacts(self, mock_context, build_inputs):
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        messages = call_args[0][0]
        user_msg = messages[1].content
        assert "Implementation Plan" in user_msg
        assert "Strategy Analysis" in user_msg
        assert "Build a CLI tool" in user_msg


class TestDevBuildFileClassification:
    async def test_yaml_classified_as_config(self, mock_context, build_inputs):
        yaml_response = "```yaml:config.yaml\nkey: value\n```\n"
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=yaml_response),
        )
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        assert result.outputs["artifacts"][0]["type"] == "config"
        assert result.outputs["artifacts"][0]["media_type"] == "text/yaml"


# ---------------------------------------------------------------------------
# QATestHandler
# ---------------------------------------------------------------------------


class TestQABuildProducesTestArtifacts:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_qa_build_produces_test_artifacts(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert result.success is True
        artifacts = result.outputs["artifacts"]
        # 2 test files + 1 test_report.md
        assert len(artifacts) == 3
        # First two are test artifacts
        for art in artifacts[:2]:
            assert art["type"] == "test"
        assert artifacts[0]["name"] == "tests/test_main.py"
        assert artifacts[1]["name"] == "tests/test_utils.py"
        # Last is the test report
        assert artifacts[2]["name"] == "test_report.md"
        assert artifacts[2]["type"] == "test_report"

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_qa_build_summary(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert "[qa]" in result.outputs["summary"]
        assert result.outputs["role"] == "qa"


class TestQABuildParseFailure:
    async def test_qa_build_parse_failure(self, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_NO_FENCES_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert result.success is False
        assert "No valid fenced code blocks found" in result.error
        # #566: marker present on the qa path too (the pf-32 live class).
        assert result.outputs["emission_failure"]["reason"] == "no_fenced_blocks"

    async def test_qa_bare_fence_recovered_via_expected_artifact(self, mock_context, qa_inputs):
        """#566 end-to-end at the handler: the pf-32 emission shape (bare
        ```python fence, no filename, unterminated) succeeds when the task
        expects exactly one artifact — no failure, no retry burned."""
        qa_inputs = {
            **qa_inputs,
            "subtask_focus": "runs API suite",
            "subtask_description": "pytest suite",
            "expected_artifacts": ["backend/tests/test_runs.py"],
        }
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(
                role="assistant",
                content="```python\nimport pytest\n\ndef test_ok(client):\n    assert True\n",
            ),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        names = [a["name"] for a in result.outputs["artifacts"]]
        assert "backend/tests/test_runs.py" in names
        assert "emission_failure" not in result.outputs


class TestQABuildPromptContent:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_prompt_includes_source_and_plan(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        messages = call_args[0][0]
        user_msg = messages[1].content
        assert "Validation Plan" in user_msg
        assert "Source Files to Test" in user_msg
        assert "def main():" in user_msg


# ---------------------------------------------------------------------------
# Bootstrap registration
# ---------------------------------------------------------------------------


class TestBuildHandlerBootstrap:
    def test_dev_build_in_handler_configs(self):
        registered = {entry[0]: entry[1] for entry in HANDLER_CONFIGS}
        assert DevelopmentDevelopHandler in registered
        assert registered[DevelopmentDevelopHandler] == ("dev",)

    def test_qa_build_in_handler_configs(self):
        registered = {entry[0]: entry[1] for entry in HANDLER_CONFIGS}
        assert QATestHandler in registered
        assert registered[QATestHandler] == ("qa",)


# ---------------------------------------------------------------------------
# Capability ID and properties
# ---------------------------------------------------------------------------


class TestBuildHandlerProperties:
    def test_dev_build_capability_id(self):
        handler = DevelopmentDevelopHandler()
        assert handler.task_type == "development.develop"
        assert handler.name == "development_develop_handler"
        assert "dev" in handler.description

    def test_qa_build_capability_id(self):
        handler = QATestHandler()
        assert handler.task_type == "qa.test"
        assert handler.name == "qa_test_handler"
        assert "qa" in handler.description


# ---------------------------------------------------------------------------
# Vault fallback (D3)
# ---------------------------------------------------------------------------


class TestDevBuildVaultFallback:
    async def test_vault_fallback_resolves_missing_content(self, mock_context):
        """When artifact_contents is empty, vault fallback resolves from refs."""
        from datetime import datetime

        from squadops.cycles.models import ArtifactRef

        plan_ref = ArtifactRef(
            artifact_id="art_001",
            project_id="test",
            artifact_type="document",
            filename="implementation_plan.md",
            content_hash="abc",
            size_bytes=100,
            media_type="text/markdown",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        vault = AsyncMock()
        vault.retrieve = AsyncMock(return_value=(plan_ref, b"# Plan\nBuild it."))

        inputs = {
            "prd": "Build a CLI tool.",
            "artifact_contents": {},
            "artifact_vault": vault,
            "artifact_refs": ["art_001"],
        }

        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, inputs)

        assert result.success is True
        # Called twice: once for implementation_plan, once for strategy_analysis
        assert vault.retrieve.call_count == 2
        vault.retrieve.assert_any_call("art_001")
        # Plan content should appear in the LLM prompt
        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "Plan" in user_msg

    async def test_vault_fallback_fails_when_vault_has_no_match(self, mock_context):
        """When vault has no matching artifacts, handler returns failure."""
        from datetime import datetime

        from squadops.cycles.models import ArtifactRef

        other_ref = ArtifactRef(
            artifact_id="art_099",
            project_id="test",
            artifact_type="document",
            filename="unrelated.md",
            content_hash="abc",
            size_bytes=100,
            media_type="text/markdown",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        vault = AsyncMock()
        vault.retrieve = AsyncMock(return_value=(other_ref, b"unrelated"))

        inputs = {
            "prd": "Build a CLI tool.",
            "artifact_contents": {},
            "artifact_vault": vault,
            "artifact_refs": ["art_099"],
        }

        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, inputs)

        assert result.success is False
        assert "Required plan artifacts not available" in result.error


class TestQABuildVaultFallback:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_qa_vault_fallback_resolves_validation_plan(self, _mock_run, mock_context):
        """QA handler falls back to vault for validation_plan.md."""
        from datetime import datetime

        from squadops.cycles.models import ArtifactRef

        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )

        plan_ref = ArtifactRef(
            artifact_id="art_val",
            project_id="test",
            artifact_type="document",
            filename="validation_plan.md",
            content_hash="abc",
            size_bytes=100,
            media_type="text/markdown",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        vault = AsyncMock()
        vault.retrieve = AsyncMock(return_value=(plan_ref, b"# Test Plan"))

        inputs = {
            "prd": "Build a CLI tool.",
            "artifact_contents": {
                "src/main.py": "def main(): pass",
            },
            "artifact_vault": vault,
            "artifact_refs": ["art_val"],
        }

        handler = QATestHandler()
        result = await handler.handle(mock_context, inputs)

        assert result.success is True
        vault.retrieve.assert_called_once_with("art_val")


# ---------------------------------------------------------------------------
# LangFuse generation recording
# ---------------------------------------------------------------------------


class TestDevBuildLangFuseRecording:
    async def test_langfuse_generation_recorded(self, build_inputs):
        """When correlation_context and llm_obs are present, generation is recorded."""
        ctx = MagicMock()
        _llm_mock = AsyncMock(
            return_value=ChatMessage(
                role="assistant",
                content=LLM_MULTI_FILE_RESPONSE,
            ),
        )
        ctx.ports.llm.chat = _llm_mock
        ctx.ports.llm.chat_stream_with_usage = _llm_mock
        ctx.ports.llm.default_model = "ollama/llama3"
        assembled = MagicMock()
        assembled.content = "You are a dev agent."
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)

        # Enable LangFuse
        llm_obs = MagicMock()
        ctx.ports.llm_observability = llm_obs
        ctx.ports.request_renderer = None
        ctx.correlation_context = MagicMock()

        handler = DevelopmentDevelopHandler()
        result = await handler.handle(ctx, build_inputs)

        assert result.success is True
        llm_obs.record_generation.assert_called_once()
        call_args = llm_obs.record_generation.call_args
        assert call_args[0][0] is ctx.correlation_context  # first arg: context
        gen_record = call_args[0][1]
        assert gen_record.model == "ollama/llama3"


class TestQABuildLangFuseRecording:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_langfuse_generation_recorded(self, _mock_run, qa_inputs):
        """QA handler records generation when LangFuse is enabled."""
        ctx = MagicMock()
        _llm_mock = AsyncMock(
            return_value=ChatMessage(
                role="assistant",
                content=LLM_TEST_FILE_RESPONSE,
            ),
        )
        ctx.ports.llm.chat = _llm_mock
        ctx.ports.llm.chat_stream_with_usage = _llm_mock
        ctx.ports.llm.default_model = "ollama/llama3"
        assembled = MagicMock()
        assembled.content = "You are a QA agent."
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)

        llm_obs = MagicMock()
        ctx.ports.llm_observability = llm_obs
        ctx.ports.request_renderer = None
        ctx.correlation_context = MagicMock()

        handler = QATestHandler()
        result = await handler.handle(ctx, qa_inputs)

        assert result.success is True
        llm_obs.record_generation.assert_called_once()


# ---------------------------------------------------------------------------
# QA test execution integration
# ---------------------------------------------------------------------------


class TestQATestReportArtifact:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_test_report_artifact_present(self, _mock_run, mock_context, qa_inputs):
        """test_report.md artifact is always present when tests are extracted."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        report_arts = [a for a in result.outputs["artifacts"] if a["name"] == "test_report.md"]
        assert len(report_arts) == 1
        assert report_arts[0]["type"] == "test_report"
        assert report_arts[0]["media_type"] == "text/markdown"
        assert "all tests passed" in report_arts[0]["content"]


class TestQAHandlerSucceedsWhenTestsFail:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_FAILED)
    async def test_handler_succeeds_when_tests_fail(self, _mock_run, mock_context, qa_inputs):
        """Handler returns success=True even when tests fail — failures are evidence."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert result.success is True
        assert result.outputs["test_result"]["tests_passed"] is False
        assert result.outputs["test_result"]["exit_code"] == 1


class TestQAHandlerSucceedsWhenTestsNotExecuted:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_NOT_RUN)
    async def test_handler_succeeds_when_tests_not_executed(
        self, _mock_run, mock_context, qa_inputs
    ):
        """Handler returns success=True even when tests couldn't run."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert result.success is True
        assert result.outputs["test_result"]["executed"] is False


class TestQASummaryIncludesTestOutcome:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_summary_includes_passed(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)
        assert "all tests passed" in result.outputs["summary"]

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_FAILED)
    async def test_summary_includes_failed(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)
        assert "tests failed" in result.outputs["summary"]

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_NOT_RUN)
    async def test_summary_includes_not_run(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)
        assert "tests not run" in result.outputs["summary"]


# ---------------------------------------------------------------------------
# File classification expansion (SIP-0072 Phase 1)
# ---------------------------------------------------------------------------


class TestClassifyFileJS:
    def test_js_classified_as_source(self):
        assert _classify_file("app.js") == ("source", "text/javascript")

    def test_jsx_classified_as_source(self):
        assert _classify_file("App.jsx") == ("source", "text/javascript")

    def test_mjs_classified_as_source(self):
        assert _classify_file("utils.mjs") == ("source", "text/javascript")

    def test_ts_classified_as_source(self):
        assert _classify_file("app.ts") == ("source", "text/typescript")

    def test_tsx_classified_as_source(self):
        assert _classify_file("App.tsx") == ("source", "text/typescript")


class TestClassifyFileWebAssets:
    def test_css_classified_as_source(self):
        assert _classify_file("styles.css") == ("source", "text/css")

    def test_html_classified_as_source(self):
        assert _classify_file("index.html") == ("source", "text/html")


class TestClassifyFileFilenameMap:
    def test_package_json_classified_as_config(self):
        assert _classify_file("package.json") == ("config", "application/json")

    def test_vite_config_classified_as_config(self):
        assert _classify_file("vite.config.js") == ("config", "text/javascript")

    def test_tsconfig_classified_as_config(self):
        assert _classify_file("tsconfig.json") == ("config", "application/json")

    def test_requirements_txt_still_config(self):
        assert _classify_file("requirements.txt") == ("config", "text/plain")


class TestClassifyFileExistingBehavior:
    def test_py_still_source(self):
        assert _classify_file("main.py") == ("source", "text/x-python")

    def test_md_still_document(self):
        assert _classify_file("README.md") == ("document", "text/markdown")

    def test_yaml_still_config(self):
        assert _classify_file("config.yaml") == ("config", "text/yaml")

    def test_json_still_config(self):
        assert _classify_file("data.json") == ("config", "application/json")

    def test_filename_map_takes_precedence(self):
        """package.json uses filename map (config), not ext map (config)."""
        result = _classify_file("package.json")
        assert result == ("config", "application/json")


# ---------------------------------------------------------------------------
# _is_test_file helper (SIP-0072 Phase 2)
# ---------------------------------------------------------------------------


class TestIsTestFilePython:
    def test_test_prefix_py(self):
        assert _is_test_file("test_api.py", ("test_*.py", "*_test.py")) is True

    def test_suffix_py(self):
        assert _is_test_file("api_test.py", ("test_*.py", "*_test.py")) is True

    def test_non_test_py(self):
        assert _is_test_file("main.py", ("test_*.py", "*_test.py")) is False

    def test_nested_path(self):
        assert _is_test_file("tests/test_api.py", ("test_*.py", "*_test.py")) is True

    def test_deeply_nested_path(self):
        assert _is_test_file("backend/tests/test_api.py", ("test_*.py", "*_test.py")) is True


class TestIsTestFileJS:
    def test_test_jsx(self):
        assert _is_test_file("App.test.jsx", ("*.test.jsx", "*.test.js")) is True

    def test_test_js(self):
        assert _is_test_file("utils.test.js", ("*.test.jsx", "*.test.js")) is True

    def test_spec_jsx(self):
        assert _is_test_file("App.spec.jsx", ("*.spec.jsx",)) is True

    def test_non_test_jsx(self):
        assert _is_test_file("App.jsx", ("*.test.jsx", "*.test.js")) is False

    def test_dunder_tests_dir(self):
        assert (
            _is_test_file(
                "frontend/src/__tests__/App.test.jsx",
                ("*.test.jsx",),
            )
            is True
        )

    def test_dunder_tests_dir_at_the_workspace_root(self):
        """#1539: on the App Router stack every suite lives at the root, so the directory
        clause has to read a LEADING ``__tests__/`` as well as an embedded one.

        Bug this catches: ``"/__tests__/" in path`` never matched a root-level path, so a
        fixture module the runner imports — named like source, matching no ``*.test.ts``
        pattern — was handed to the qa author as application source.
        """
        assert _is_test_file("__tests__/helpers.ts", ("*.test.ts", "*.test.tsx")) is True

    def test_the_token_must_be_a_path_segment_not_a_substring(self):
        """A source file whose NAME merely contains the token is still source.

        Bug this catches: fixing #1539 by dropping the slashes (``"__tests__" in path``)
        would swallow ``app/my__tests__util.ts`` and hide a real source file from the author.
        """
        assert _is_test_file("app/my__tests__util.ts", ("*.test.ts",)) is False
        assert _is_test_file("__tests__helpers/util.ts", ("*.test.ts",)) is False

    def test_dunder_tests_dir_even_without_pattern_match(self):
        """Files inside __tests__/ are test files regardless of pattern."""
        assert (
            _is_test_file(
                "frontend/src/__tests__/helpers.js",
                ("*.test.jsx",),
            )
            is True
        )


# ---------------------------------------------------------------------------
# DevelopmentDevelopHandler capability selection (SIP-0072 Phase 2)
# ---------------------------------------------------------------------------


class TestDevHandlerCapabilityDefault:
    async def test_default_capability_is_python_cli(self, mock_context, build_inputs):
        """Without resolved_config, handler defaults to python_cli."""
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        messages = call_args[0][0]
        system_msg = messages[0].content
        assert "Python package" in system_msg
        user_msg = messages[1].content
        assert "__init__.py" in user_msg

    async def test_explicit_python_cli(self, mock_context, build_inputs):
        """Explicit development_profile=python_cli reproduces default behavior."""
        build_inputs["resolved_config"] = {"development_profile": "python_cli"}
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "RELATIVE imports" in user_msg
        assert "python -m" in user_msg


class TestDevHandlerFullstackCapability:
    async def test_fullstack_prompt_contains_backend_frontend(self, mock_context, build_inputs):
        build_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is True
        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        messages = call_args[0][0]
        user_msg = messages[1].content
        assert "backend/" in user_msg
        assert "frontend/" in user_msg

    async def test_fullstack_prompt_does_not_contain_python_only_guidance(
        self,
        mock_context,
        build_inputs,
    ):
        build_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "__init__.py" not in user_msg
        assert "python -m" not in user_msg

    async def test_fullstack_system_prompt_mentions_fullstack(self, mock_context, build_inputs):
        build_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        system_msg = call_args[0][0][0].content
        assert "fullstack" in system_msg.lower() or "backend" in system_msg.lower()


class TestDevHandlerUnknownCapability:
    async def test_unknown_capability_fails(self, mock_context, build_inputs):
        build_inputs["resolved_config"] = {"development_profile": "unknown_stack"}
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is False
        assert "Unknown" in result.error
        assert "python_cli" in result.error

    async def test_unknown_capability_does_not_call_llm(self, mock_context, build_inputs):
        build_inputs["resolved_config"] = {"development_profile": "unknown_stack"}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        mock_context.ports.llm.chat_stream_with_usage.assert_not_called()


# ---------------------------------------------------------------------------
# QATestHandler capability selection (SIP-0072 Phase 2)
# ---------------------------------------------------------------------------


class TestQASourceFilterPythonCli:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_python_cli_picks_py_files(self, _mock_run, mock_context, qa_inputs):
        """Default capability filters to .py files only."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "src/main.py" in user_msg
        assert "src/utils.py" in user_msg

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_python_cli_excludes_test_files(self, _mock_run, mock_context):
        """Source filter excludes test_*.py files."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        inputs = {
            "prd": "Test project.",
            "artifact_contents": {
                "validation_plan.md": "# Plan",
                "src/main.py": "def main(): pass",
                "test_main.py": "def test_main(): pass",
            },
        }
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "src/main.py" in user_msg
        assert "test_main.py" not in user_msg


class TestQASourceFilterFullstack:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_fullstack_picks_py_and_jsx(self, _mock_run, mock_context):
        """Fullstack capability includes both .py and .jsx source files."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        inputs = {
            "prd": "Fullstack app.",
            "resolved_config": {"development_profile": "fullstack_fastapi_react"},
            "artifact_contents": {
                "validation_plan.md": "# Plan",
                "backend/main.py": "from fastapi import FastAPI",
                "frontend/src/App.jsx": "export default function App() {}",
                "frontend/src/App.test.jsx": "test('renders', () => {})",
                "backend/tests/test_api.py": "def test_api(): pass",
            },
        }
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        # Source files included in ### headings
        assert "### backend/main.py" in user_msg
        assert "### frontend/src/App.jsx" in user_msg
        # Test files excluded from ### headings
        assert "### frontend/src/App.test.jsx" not in user_msg
        assert "### backend/tests/test_api.py" not in user_msg


class TestQAPromptCapability:
    """test_prompt_supplement appears in user prompt (not system prompt)."""

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_python_cli_user_prompt_mentions_pytest(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "pytest" in user_msg

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_react_app_user_prompt_mentions_vitest(self, _mock_run, mock_context):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        inputs = {
            "prd": "React app.",
            "resolved_config": {"development_profile": "react_app"},
            "artifact_contents": {
                "validation_plan.md": "# Plan",
                "src/App.jsx": "export default function App() {}",
            },
        }
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "vitest" in user_msg.lower()

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_fullstack_user_prompt_mentions_both(self, _mock_run, mock_context):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        inputs = {
            "prd": "Fullstack app.",
            "resolved_config": {"development_profile": "fullstack_fastapi_react"},
            "artifact_contents": {
                "validation_plan.md": "# Plan",
                "backend/main.py": "from fastapi import FastAPI",
            },
        }
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "pytest" in user_msg
        assert "vitest" in user_msg.lower()


class TestQAUnknownCapability:
    async def test_unknown_capability_fails(self, mock_context, qa_inputs):
        qa_inputs["resolved_config"] = {"development_profile": "nonexistent"}
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert result.success is False
        assert "Unknown" in result.error


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("backend/main.py", "python"),
        ("frontend/App.jsx", "javascript"),
        ("module.mjs", "javascript"),
        ("Component.tsx", "typescript"),
        ("tests/criterion_T1.spec.luau", "luau"),
        ("console/package.json", "json"),
        ("data.YAML", "yaml"),
        # No table entry and no extension: the neutral word, never another language's name.
        ("art/tower.blend", "text"),
        ("Makefile", "text"),
        ("releases/v1.2/notes", "text"),
    ],
)
def test_a_files_fence_names_its_own_language(path, language):
    """Bug caught (#3136): every file that wasn't JavaScript or TypeScript fenced as Python, so a
    Luau product's spec was asked for as ``python:tests/….spec.luau``; and a dot in a folder's
    name read as the file's extension."""
    from squadops.capabilities.handlers.fenced_parser import fence_language

    assert fence_language(path) == language


class TestQAUserPromptFenceLang:
    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_jsx_files_fenced_as_javascript(self, _mock_run, mock_context):
        """JSX source files use ```javascript fences, not ```python."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        inputs = {
            "prd": "React app.",
            "resolved_config": {"development_profile": "react_app"},
            "artifact_contents": {
                "validation_plan.md": "# Plan",
                "src/App.jsx": "export default function App() {}",
            },
        }
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        call_args = mock_context.ports.llm.chat_stream_with_usage.call_args
        user_msg = call_args[0][0][1].content
        assert "```javascript" in user_msg
        assert "```python" not in user_msg


# ---------------------------------------------------------------------------
# SIP-0073: Token budget + timeout wiring
# ---------------------------------------------------------------------------


class TestDevHandlerTokenBudget:
    """Dev handler passes max_tokens and timeout_seconds to chat()."""

    async def test_python_cli_max_tokens(self, mock_context, build_inputs):
        """Default python_cli → max_tokens=4000."""
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["max_tokens"] == 4000

    async def test_fullstack_max_tokens(self, mock_context, build_inputs):
        """fullstack_fastapi_react → max_tokens=12000."""
        build_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["max_tokens"] == 12000

    async def test_model_spec_caps_tokens(self, mock_context, build_inputs):
        """When model spec has lower limit, max_tokens is capped."""
        # qwen2.5:7b has default_max_completion=4096
        mock_context.ports.llm.default_model = "qwen2.5:7b"
        build_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        # min(12000, 4096) = 4096
        assert call_kwargs["max_tokens"] == 4096

    async def test_unknown_model_uses_capability_tokens(self, mock_context, build_inputs):
        """Unknown model → no capping, uses capability's max_completion_tokens."""
        mock_context.ports.llm.default_model = "unknown"
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["max_tokens"] == 4000

    async def test_default_timeout(self, mock_context, build_inputs):
        """No generation_timeout in config → falls back to 300."""
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["timeout_seconds"] == 300

    async def test_config_timeout(self, mock_context, build_inputs):
        """generation_timeout from resolved_config is forwarded."""
        build_inputs["resolved_config"] = {"generation_timeout": 600}
        handler = DevelopmentDevelopHandler()
        await handler.handle(mock_context, build_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["timeout_seconds"] == 600


class TestDevHandlerPromptGuard:
    """Dev handler catches prompt overflow ValueError."""

    async def test_prompt_overflow_returns_failure(self, mock_context, build_inputs):
        """When prompt exceeds context window, handler returns structured failure."""
        import json

        # Use a known small model and a very large PRD
        mock_context.ports.llm.default_model = "qwen2.5:7b"
        build_inputs["prd"] = "x" * 200000  # ~50K tokens, exceeds 8K context
        handler = DevelopmentDevelopHandler()
        result = await handler.handle(mock_context, build_inputs)

        assert result.success is False
        payload = json.loads(result.error)
        assert payload["error_code"] == "PROMPT_EXCEEDS_CONTEXT_WINDOW"
        mock_context.ports.llm.chat_stream_with_usage.assert_not_called()


class TestQAHandlerTokenBudget:
    """QA handler passes max_tokens and timeout_seconds to chat()."""

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_python_cli_max_tokens(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["max_tokens"] == 4000

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_fullstack_max_tokens(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        qa_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["max_tokens"] == 12000

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_default_timeout(self, _mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_kwargs = mock_context.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert call_kwargs["timeout_seconds"] == 300


class TestQAHandlerTestTimeout:
    """QA handler passes capability.test_timeout_seconds to test runner."""

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_python_cli_test_timeout(self, mock_run, mock_context, qa_inputs):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        call_kwargs = mock_run.call_args.kwargs
        assert call_kwargs["timeout_seconds"] == 60

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_fullstack_test_timeout(self, _mock_run, mock_context, qa_inputs):
        """fullstack_fastapi_react → test runner gets timeout_seconds=180."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        qa_inputs["resolved_config"] = {"development_profile": "fullstack_fastapi_react"}
        qa_inputs["artifact_contents"]["backend/main.py"] = "from fastapi import FastAPI"

        with patch(
            "squadops.capabilities.handlers.test_runner.run_fullstack_tests",
            return_value=_MOCK_TEST_RESULT_PASSED,
        ) as mock_fullstack:
            handler = QATestHandler()
            await handler.handle(mock_context, qa_inputs)

            call_kwargs = mock_fullstack.call_args.kwargs
            assert call_kwargs["timeout_seconds"] == 180


class TestBuilderNoTokenBudget:
    """Builder handler calls chat_stream_with_usage() without max_tokens (D2)."""

    async def test_builder_no_max_tokens(self):
        from squadops.capabilities.handlers.cycle_tasks import BuilderAssembleHandler

        ctx = MagicMock()
        _llm_mock = AsyncMock(
            return_value=ChatMessage(
                role="assistant",
                content=(
                    "```python:my_app/__main__.py\n"
                    "from .main import main\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n```\n\n"
                    "```dockerfile:Dockerfile\n"
                    "FROM python:3.11-slim\nWORKDIR /app\n"
                    'COPY . .\nCMD ["python", "-m", "my_app"]\n```\n\n'
                    "```text:requirements.txt\n# none\n```\n\n"
                    "```markdown:qa_handoff.md\n"
                    "## How to Run\npython -m my_app\n\n"
                    "## How to Test\npytest tests/\n\n"
                    "## Expected Behavior\nPrints hello\n```\n"
                ),
            ),
        )
        ctx.ports.llm.chat = _llm_mock
        ctx.ports.llm.chat_stream_with_usage = _llm_mock
        ctx.ports.llm.default_model = "test-model"
        assembled = MagicMock()
        assembled.content = "You are a builder agent."
        ctx.ports.prompt_service.get_system_prompt = MagicMock(return_value=assembled)
        ctx.ports.llm_observability = None
        ctx.ports.request_renderer = None
        ctx.correlation_context = None

        inputs = {
            "prd": "Build something.",
            "artifact_contents": {
                "my_app/main.py": "def main():\n    print('hello')",
            },
            "resolved_config": {"build_profile": "python_cli_builder"},
        }
        handler = BuilderAssembleHandler()
        result = await handler.handle(ctx, inputs)

        assert result.success is True
        call_kwargs = ctx.ports.llm.chat_stream_with_usage.call_args.kwargs
        assert "max_tokens" not in call_kwargs
        assert "timeout_seconds" not in call_kwargs


# ---------------------------------------------------------------------------
# QATestHandler — execute-only retest mode (#456)
# ---------------------------------------------------------------------------


class TestQARetestExecuteOnly:
    """#456: ``retest_files`` puts the handler in execute-only mode — the
    correction loop re-runs a repaired suite for fresh behavioral evidence.
    A retest that generates (calls the LLM) would re-roll the repaired suite
    and discard the patch; a retest that fabricates a pass without executing
    is the false-green the whole fix exists to prevent."""

    def _retest_inputs(self, qa_inputs):
        return {
            **qa_inputs,
            "retest_files": [
                {
                    "filename": "tests/test_api.py",
                    "content": "def test_ok():\n    assert True\n",
                }
            ],
        }

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_retest_passes_without_llm(self, _mock_run, mock_context, qa_inputs):
        handler = QATestHandler()
        result = await handler.handle(mock_context, self._retest_inputs(qa_inputs))

        assert result.success is True
        mock_context.ports.llm.chat_stream_with_usage.assert_not_called()
        assert result.outputs["test_result"]["tests_passed"] is True
        assert result.outputs["validation_result"]["passed"] is True
        # Fresh execution report accompanies the evidence.
        names = [a["name"] for a in result.outputs["artifacts"]]
        assert "test_report.md" in names

    @pytest.mark.parametrize("retest", [True, False], ids=["retest", "first_pass"])
    async def test_a_missing_pytest_is_recorded_as_missing_tooling(
        self, mock_context, qa_inputs, monkeypatch, retest
    ):
        """#3921: the runner says why the suite did not run, and the handler has to carry it.
        Dropped from ``test_result``, every unexecuted suite reads ``subject_missing``, which
        is attributed to the producer."""
        import importlib.util

        from squadops.cycles.verification_integrity import NotExecutedReason, ResultStatus
        from squadops.cycles.verification_normalize import normalize_task_checks

        real = importlib.util.find_spec
        monkeypatch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *a, **k: None if name == "pytest" else real(name, *a, **k),
        )
        mock_context.ports.llm.chat.return_value = ChatMessage(
            role="assistant",
            content="```python:tests/test_api.py\ndef test_ok():\n    assert True\n```\n",
        )
        inputs = (
            self._retest_inputs(qa_inputs)
            if retest
            else {
                **qa_inputs,
                "resolved_config": {"output_validation": True, "max_self_eval_passes": 0},
            }
        )

        result = await QATestHandler().handle(mock_context, inputs)

        assert result.success is False
        checks = normalize_task_checks(result.outputs)
        tests_pass = next(c for c in checks if c.check_id == "tests_pass")
        assert tests_pass.status == ResultStatus.SKIPPED
        assert tests_pass.reason == NotExecutedReason.MISSING_TOOLING

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_FAILED)
    async def test_retest_failure_is_semantic_failure_with_evidence(
        self, _mock_run, mock_context, qa_inputs
    ):
        from squadops.cycles.task_outcome import TaskOutcome

        handler = QATestHandler()
        result = await handler.handle(mock_context, self._retest_inputs(qa_inputs))

        assert result.success is False
        assert result.outputs["outcome_class"] == TaskOutcome.SEMANTIC_FAILURE
        assert result.outputs["test_result"]["tests_passed"] is False
        assert result.outputs["test_result"]["exit_code"] == 1
        rows = result.outputs["validation_result"]["checks"]
        tests_row = next(r for r in rows if r["check"] == "tests_pass")
        assert tests_row["executed"] is True
        assert tests_row["passed"] is False

    async def test_retest_with_no_usable_files_fails(self, mock_context, qa_inputs):
        handler = QATestHandler()
        result = await handler.handle(
            mock_context, {**qa_inputs, "retest_files": [{"content": "orphan"}]}
        )

        assert result.success is False
        assert "retest_files" in (result.error or "")

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_retest_stub_fallback_blocks_even_when_suite_passes(
        self, _mock_run, mock_context, qa_inputs
    ):
        """A repair that hides the entrypoint behind an ImportError stub passes
        pytest against the stub — the #276 false-green — and must still fail."""
        stub_suite = {
            **qa_inputs,
            "retest_files": [
                {
                    "filename": "tests/test_api.py",
                    "content": (
                        "try:\n"
                        "    from src.main import app\n"
                        "except ImportError:\n"
                        "    from fastapi import FastAPI\n"
                        "    app = FastAPI()\n"
                        "def test_ok():\n    assert app\n"
                    ),
                }
            ],
        }
        handler = QATestHandler()
        result = await handler.handle(mock_context, stub_suite)

        assert result.success is False
        rows = result.outputs["validation_result"]["checks"]
        stub_row = next(r for r in rows if r["check"] == "no_stub_fallback_tests")
        assert stub_row["passed"] is False
        assert "tests/test_api.py" in stub_row["offenders"]

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_clean_suite_still_banks_an_authenticity_row(
        self, _mock_run, mock_context, qa_inputs
    ):
        """#986: a passing authenticity check must leave a record, not silence.

        The detectors used to append a row only on a hit, so a run record that
        omitted ``no_self_mocking_tests`` was consistent with two opposite
        histories — the suite was checked and clean, or the check never ran over
        it. `cyc_6651d552e06a` banked exactly that absence and the run could not
        say which. The row's ``inspected`` list is what separates them.
        """
        clean = {
            **qa_inputs,
            "retest_files": [
                {
                    "filename": "__tests__/runs.test.ts",
                    "content": (
                        "import { POST } from '@/app/api/runs/route'\n"
                        "it('creates', async () => {\n"
                        "  const res = await POST(new Request('http://t/api/runs'))\n"
                        "  expect(res.status).toBe(201)\n"
                        "})\n"
                    ),
                }
            ],
        }
        from squadops.stacks.stack_nextjs_ts import APP_INVOCATION

        handler = QATestHandler()
        # #1126: the detector judges through the STACK's declaration of "invokes the
        # app"; this suite is Next.js-shaped, so hand it that stack's definition.
        with patch.object(QATestHandler, "_app_invocation", return_value=APP_INVOCATION):
            result = await handler.handle(mock_context, clean)

        assert result.success is True
        rows = result.outputs["validation_result"]["checks"]
        mock_row = next(r for r in rows if r["check"] == "no_self_mocking_tests")
        assert mock_row["passed"] is True
        assert mock_row["inspected"] == ["__tests__/runs.test.ts"]
        assert "offenders" not in mock_row

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_unknown_stack_banks_the_self_mocking_row_as_not_looked(
        self, _mock_run, mock_context, qa_inputs
    ):
        """#1126: with no registered stack the detector has no definition of "invokes
        the app" and judges nothing — the row is banked with an EMPTY inventory (#986's
        "did not look"), never as a clean pass over files it could not judge."""
        unknown = {
            **{k: v for k, v in qa_inputs.items() if k != "resolved_config"},
            "retest_files": [
                {
                    "filename": "__tests__/runs.test.ts",
                    "content": "global.fetch = vi.fn()\nit('x', () => {})\n",
                }
            ],
        }
        result = await QATestHandler().handle(mock_context, unknown)

        rows = result.outputs["validation_result"]["checks"]
        mock_row = next(r for r in rows if r["check"] == "no_self_mocking_tests")
        assert mock_row["passed"] is True
        assert mock_row["inspected"] == []
        assert "offenders" not in mock_row

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_authenticity_row_shows_when_a_detector_had_nothing_to_read(
        self, _mock_run, mock_context, qa_inputs
    ):
        """#986: an empty ``inspected`` is the signal that the check was fed the
        wrong file set — the failure mode a bare pass/absence cannot express."""
        handler = QATestHandler()
        result = await handler.handle(mock_context, self._retest_inputs(qa_inputs))

        rows = result.outputs["validation_result"]["checks"]
        by_check = {r["check"]: r for r in rows}
        # A python-only repair: the JS detector genuinely had no candidates, and
        # says so, rather than passing indistinguishably from a real inspection.
        assert by_check["no_self_mocking_tests"]["inspected"] == []
        assert by_check["no_stub_fallback_tests"]["inspected"] == ["tests/test_api.py"]
        assert by_check["no_self_mocking_tests"]["passed"] is True


# ---------------------------------------------------------------------------
# QATestHandler — contract probe emission (SIP-0098 phase 98.5)
# ---------------------------------------------------------------------------


class TestQAContractProbeEmission:
    """98.5: bind mode injects ``contract_probes`` into qa.test inputs; the handler
    reconstructs the probes, boots the materialized workspace via the probe runner,
    and appends criterion-ID-stamped rows to ``validation_result.checks`` — additive
    evidence on both the generate and retest paths. Without this, probe criteria
    never execute in a live cycle and the rollup under-counts contract coverage."""

    _PROBES = [
        {
            "id": "vc-probe-create",
            "subject": "backend",
            "request": {"method": "POST", "path": "/items", "json": {"title": "x"}},
            "expect": {"status": 200},
        },
        {
            "id": "vc-probe-dup",
            "subject": "backend",
            "request": {"method": "POST", "path": "/items", "json": {"title": "x"}},
            "expect": {"status": 409},
        },
    ]

    def _fake_run_probes(self, captured):
        from squadops.capabilities.handlers.probe_runner import ProbeOutcome

        def fake(workspace, probes, *, stack=""):
            captured["probe_ids"] = [p.id for p in probes]
            captured["stack"] = stack
            captured["files"] = sorted(
                str(p.relative_to(workspace)) for p in workspace.rglob("*") if p.is_file()
            )
            return [
                ProbeOutcome("vc-probe-create", "passed", None),
                ProbeOutcome("vc-probe-dup", "failed", "status 200 != expected 409"),
            ]

        return fake

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_the_handler_names_the_stack_it_is_probing(
        self, _mock_run, mock_context, qa_inputs, monkeypatch
    ):
        """#822 end to end. The runner can only boot the right app if the handler tells it
        which stack this cycle builds; before this, nothing did, and every stack was booted
        with `uvicorn backend.main:app`."""
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        captured = {}
        monkeypatch.setattr(
            "squadops.capabilities.handlers.cycle.qa_test.run_probes",
            self._fake_run_probes(captured),
        )

        await QATestHandler().handle(
            mock_context,
            {
                **qa_inputs,
                "contract_probes": self._PROBES,
                "resolved_config": {"build_profile": "fullstack_fastapi_react"},
            },
        )

        assert captured["stack"] == "fullstack_fastapi_react"

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_generate_path_appends_probe_rows(
        self, _mock_run, mock_context, qa_inputs, monkeypatch
    ):
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        captured = {}
        monkeypatch.setattr(
            "squadops.capabilities.handlers.cycle.qa_test.run_probes",
            self._fake_run_probes(captured),
        )
        handler = QATestHandler()
        result = await handler.handle(mock_context, {**qa_inputs, "contract_probes": self._PROBES})

        # Probes reconstructed from wire dicts and run against the materialized
        # source workspace (the same artifacts the suite validated).
        assert captured["probe_ids"] == ["vc-probe-create", "vc-probe-dup"]
        assert captured["files"] == ["src/main.py", "src/utils.py"]
        # #822: the handler names the stack it is probing. Empty here because this
        # fixture declares no build_profile — which is the fallback path, and the
        # runner keeps booting the historical FastAPI profile for it.
        assert captured["stack"] == ""
        # Exact evidence rows: per-probe check rows, criterion-ID-stamped, with the
        # status key normalize_task_checks requires to carry criterion_id through.
        rows = result.outputs["validation_result"]["checks"]
        assert rows == [
            {
                "check": "vc-probe-create",
                "status": "passed",
                "reason": None,
                "criterion_id": "vc-probe-create",
            },
            {
                "check": "vc-probe-dup",
                "status": "failed",
                "reason": "status 200 != expected 409",
                "criterion_id": "vc-probe-dup",
            },
        ]
        # #2308: a failed probe fails the task's RESULT, which is what the executor routes by.
        # This line asserted ``success is True`` until #2308: #1223 marked only the outputs, so
        # the task stayed successful and the run was rejected with no correction round.
        assert result.success is False
        assert result.error == "contract probe(s) failed: vc-probe-dup: status 200 != expected 409"

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_retest_path_appends_probe_rows(
        self, _mock_run, mock_context, qa_inputs, monkeypatch
    ):
        # #456 execute-only retest must carry probe evidence too, or a repaired
        # run's rollup under-counts contract-criterion coverage.
        captured = {}
        monkeypatch.setattr(
            "squadops.capabilities.handlers.cycle.qa_test.run_probes",
            self._fake_run_probes(captured),
        )
        handler = QATestHandler()
        result = await handler.handle(
            mock_context,
            {
                **qa_inputs,
                "contract_probes": self._PROBES,
                "retest_files": [
                    {
                        "filename": "tests/test_api.py",
                        "content": "def test_ok():\n    assert True\n",
                    }
                ],
            },
        )

        mock_context.ports.llm.chat_stream_with_usage.assert_not_called()
        rows = result.outputs["validation_result"]["checks"]
        probe_rows = [r for r in rows if r.get("criterion_id")]
        assert [r["criterion_id"] for r in probe_rows] == ["vc-probe-create", "vc-probe-dup"]
        assert probe_rows[1]["status"] == "failed"
        # #2308: a repaired suite that passes while the patched app still fails a probe is a
        # failed retest, so the repair is not accepted on the suite alone.
        assert result.success is False
        assert result.error == "contract probe(s) failed: vc-probe-dup: status 200 != expected 409"

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_malformed_probe_entry_skipped_valid_ones_still_run(
        self, _mock_run, mock_context, qa_inputs, monkeypatch
    ):
        # A non-mapping entry (wire corruption / plumbing bug) is dropped with a
        # warning; the valid probe still executes. The dropped criterion then shows
        # up as not-executed in the rollup — honest, never a silent pass.
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        captured = {}
        monkeypatch.setattr(
            "squadops.capabilities.handlers.cycle.qa_test.run_probes",
            self._fake_run_probes(captured),
        )
        handler = QATestHandler()
        await handler.handle(
            mock_context,
            {**qa_inputs, "contract_probes": ["bogus-not-a-dict", self._PROBES[0]]},
        )

        assert captured["probe_ids"] == ["vc-probe-create"]

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_no_contract_probes_input_is_byte_identical(
        self, _mock_run, mock_context, qa_inputs, monkeypatch
    ):
        # Contract-less / author-mode qa.test must not touch the probe runner and
        # must not grow a validation_result it didn't have (98.3 regression bar).
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )

        def explode(workspace, probes):
            raise AssertionError("run_probes must not be called without contract_probes")

        monkeypatch.setattr("squadops.capabilities.handlers.cycle.qa_test.run_probes", explode)
        handler = QATestHandler()
        result = await handler.handle(mock_context, qa_inputs)

        assert "validation_result" not in result.outputs


class TestEmissionRetryFeedback:
    """#566: a retry envelope carrying ``emission_retry_feedback`` gets the
    rendered format-feedback appendix appended to its user prompt — the retry
    is an aimed shot, not a blind re-roll. All prose comes from the template
    asset; the handler supplies only data lines."""

    class _Rendered:
        content = "### Prior Attempt Failed — Output Format (RENDERED-APPENDIX)"
        template_id = "request.cycle_emission_retry_feedback"
        template_version = "1"
        render_hash = "h"

    async def test_feedback_appendix_reaches_the_prompt(self, mock_context, qa_inputs):
        qa_inputs = {
            **qa_inputs,
            "emission_retry_feedback": {
                "reason": "no_fenced_blocks",
                "response_chars": 6203,
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "attempt": 1,
            },
        }
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        render_calls = [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.cycle_emission_retry_feedback"
        ]
        assert len(render_calls) == 1
        variables = render_calls[0].args[1]
        assert "6203-character" in variables["reason_line"]
        assert "backend/tests/test_runs.py" in variables["expected_files"]

        messages = mock_context.ports.llm.chat_stream_with_usage.call_args.args[0]
        user_prompt = messages[-1].content
        assert "RENDERED-APPENDIX" in user_prompt

    async def test_no_marker_means_no_render_call(self, mock_context, qa_inputs):
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, qa_inputs)

        feedback_calls = [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.cycle_emission_retry_feedback"
        ]
        assert feedback_calls == []


class TestPromptScopedContents:
    """pf-33: the focused qa prompt scopes its source dump to the packages the
    task's own artifacts live in — a backend suite prompt must not carry every
    frontend .jsx into an 18k-token prefill that pressures the completion clamp. The scoping is
    ``qa_prompt_contents.package_scoped``, which the composer's budget counts through too (#2805)."""

    _CONTENTS = {
        "backend/routes.py": "r",
        "backend/models.py": "m",
        "backend/tests/conftest.py": "c",
        "frontend/src/App.jsx": "a",
        "frontend/src/views/RunsListView.jsx": "v",
    }

    def test_backend_suite_excludes_frontend(self):
        scoped = package_scoped(self._CONTENTS, ["backend/tests/test_runs.py"])
        assert set(scoped) == {
            "backend/routes.py",
            "backend/models.py",
            "backend/tests/conftest.py",
        }

    def test_frontend_suite_excludes_backend(self):
        scoped = package_scoped(self._CONTENTS, ["frontend/src/__tests__/CoreFlow.test.jsx"])
        assert set(scoped) == {
            "frontend/src/App.jsx",
            "frontend/src/views/RunsListView.jsx",
        }

    def test_no_expected_artifacts_keeps_everything(self):
        assert package_scoped(self._CONTENTS, []) == self._CONTENTS

    def test_no_package_match_keeps_everything(self):
        """Never starve the prompt: an expected artifact in an unknown package
        falls back to the full dump rather than an empty source section."""
        assert package_scoped(self._CONTENTS, ["docs/qa_handoff.md"]) == self._CONTENTS

    def test_focused_prompt_end_to_end_scoping(self):
        handler = QATestHandler()
        prompt = handler._build_focused_prompt(
            {
                "prd": "p",
                "subtask_focus": "backend suite",
                "subtask_description": "d",
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "acceptance_criteria": ["covers endpoints"],
                "artifact_contents": self._CONTENTS,
            }
        )
        assert "backend/routes.py" in prompt
        assert "App.jsx" not in prompt


class TestFocusedPromptExpectations:
    """pf-36: the INITIAL qa prompt renders typed criteria through the
    authoritative expectations block (incl. the corrected harness_boundary
    line) — the raw dict-soup dump meant every fresh suite generation
    self-built TestClient(app) and only repairs complied."""

    def test_typed_criteria_render_as_expectations_block(self):
        handler = QATestHandler()
        prompt = handler._build_focused_prompt(
            {
                "prd": "p",
                "subtask_focus": "backend suite",
                "subtask_description": "d",
                "expected_artifacts": ["backend/tests/test_runs.py"],
                "acceptance_criteria": [
                    "covers all endpoints",
                    {
                        "check": "harness_boundary",
                        "file": "backend/tests/test_runs.py",
                        "entry_modules": ["backend.main", "app.main"],
                        "client_ctor": "TestClient",
                        "id": "scaffold-harness:backend/tests/test_runs.py",
                    },
                ],
                "artifact_contents": {},
            }
        )
        assert "### Contract Expectations (authoritative — apply exactly)" in prompt
        assert "must NOT import the app entry module" in prompt
        assert "`client` fixture" in prompt
        assert "### Acceptance Criteria (narrative)" in prompt
        assert "covers all endpoints" in prompt
        assert "'check':" not in prompt  # no dict-repr soup

    def test_prose_only_criteria_keep_plain_section(self):
        handler = QATestHandler()
        prompt = handler._build_focused_prompt(
            {
                "prd": "p",
                "subtask_focus": "f",
                "subtask_description": "d",
                "expected_artifacts": ["backend/tests/t.py"],
                "acceptance_criteria": ["only prose"],
                "artifact_contents": {},
            }
        )
        assert "Contract Expectations" not in prompt
        assert "### Acceptance Criteria (narrative)" in prompt


class TestBehaviorContractAppendix:
    """#629 / pf-54: the contract's pinned HTTP statuses reach the INITIAL
    suite-authoring prompt through the behavior-contract appendix asset. All
    five of pf-54's authored suite versions asserted 200-on-create against a
    pinned 201 — the pin existed only where the author never saw it. Data
    lines come from the executor; all prose lives in the template asset."""

    class _Rendered:
        content = "**API BEHAVIOR CONTRACT (RENDERED-BEHAVIOR-APPENDIX)**"
        template_id = "request.qa_test_behavior_contract_appendix"
        template_version = "1"
        render_hash = "h"

    def _focused_inputs(self, qa_inputs, **extra):
        return {
            **qa_inputs,
            "subtask_focus": "Backend API pytest suite",
            "subtask_description": "d",
            "expected_artifacts": ["backend/tests/test_runs.py"],
            "acceptance_criteria": [],
            **extra,
        }

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_behavior_lines_reach_the_focused_prompt(
        self, _mock_run, mock_context, qa_inputs
    ):
        inputs = self._focused_inputs(
            qa_inputs,
            api_behavior_contract=[
                "POST /runs → HTTP 201",
                "validation_error -> HTTP 422",
            ],
        )
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        calls = [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.qa_test_behavior_contract_appendix"
        ]
        assert len(calls) == 1
        behavior_lines = calls[0].args[1]["behavior_lines"]
        assert "- POST /runs → HTTP 201" in behavior_lines
        assert "- validation_error -> HTTP 422" in behavior_lines
        messages = mock_context.ports.llm.chat_stream_with_usage.call_args.args[0]
        assert "RENDERED-BEHAVIOR-APPENDIX" in messages[-1].content

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_no_behavior_input_renders_no_appendix(self, _mock_run, mock_context, qa_inputs):
        inputs = self._focused_inputs(qa_inputs)
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)
        assert not [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.qa_test_behavior_contract_appendix"
        ]

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_no_renderer_degrades_to_bare_focused_prompt(
        self, _mock_run, mock_context, qa_inputs
    ):
        # Renderer-less contexts (author mode, minimal harnesses) must not crash
        # and must still produce the focused prompt without the block.
        inputs = self._focused_inputs(qa_inputs, api_behavior_contract=["POST /runs → HTTP 201"])
        mock_context.ports.request_renderer = None
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)
        messages = mock_context.ports.llm.chat_stream_with_usage.call_args.args[0]
        assert "API BEHAVIOR CONTRACT" not in messages[-1].content
        assert "## QA Task:" in messages[-1].content


class TestDomAnchorAppendix:
    """#659 (fay-6/fay-12): the manifest-pinned testid inventory reaches the
    INITIAL suite-authoring prompt through the DOM-anchor appendix asset, so
    the suite queries the surface the view author was told to preserve instead
    of inventing roles/text — the churn that burned all five of fay-12's
    correction rounds. Data lines come from the executor; all prose lives in
    the template asset."""

    class _Rendered:
        content = "**DOM ANCHOR CONTRACT (RENDERED-DOM-APPENDIX)**"
        template_id = "request.qa_test_dom_anchor_appendix"
        template_version = "1"
        render_hash = "h"

    def _focused_inputs(self, qa_inputs, **extra):
        return {
            **qa_inputs,
            "subtask_focus": "Frontend run flow suite",
            "subtask_description": "d",
            "expected_artifacts": ["frontend/src/__tests__/Runs.test.jsx"],
            "acceptance_criteria": [],
            **extra,
        }

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_testid_lines_reach_the_focused_prompt(self, _mock_run, mock_context, qa_inputs):
        inputs = self._focused_inputs(
            qa_inputs,
            dom_testid_surface=[
                "`RunsListView` (route `/`): root container `runs-list`; "
                "anchors: `runs-list`, `run-item`",
            ],
        )
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)

        calls = [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.qa_test_dom_anchor_appendix"
        ]
        assert len(calls) == 1
        testid_lines = calls[0].args[1]["testid_lines"]
        assert "- `RunsListView`" in testid_lines
        assert "`run-item`" in testid_lines
        messages = mock_context.ports.llm.chat_stream_with_usage.call_args.args[0]
        assert "RENDERED-DOM-APPENDIX" in messages[-1].content

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_no_testid_input_renders_no_appendix(self, _mock_run, mock_context, qa_inputs):
        inputs = self._focused_inputs(qa_inputs)
        mock_context.ports.request_renderer = MagicMock()
        mock_context.ports.request_renderer.render = AsyncMock(return_value=self._Rendered())
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        handler = QATestHandler()
        await handler.handle(mock_context, inputs)
        assert not [
            c
            for c in mock_context.ports.request_renderer.render.call_args_list
            if c.args and c.args[0] == "request.qa_test_dom_anchor_appendix"
        ]


class TestRetestProbesPatchedTree:
    """#639 second half: threading contract_probes into the retest is not
    enough — the probe workspace built from dispatch-time sources alone would
    re-verify the PRE-repair app (pf-50's probe would still see the 201 the
    accepted repair had dropped). The patched files must overlay the sources,
    last-wins, same as the retest suite run."""

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_retest_probe_workspace_carries_the_patched_tree(
        self, _mock_run, mock_context, monkeypatch
    ):
        captured = {}

        def fake_run_probes(workspace, probes, *, stack=""):
            from squadops.capabilities.handlers.probe_runner import ProbeOutcome

            captured["probe_ids"] = [p.id for p in probes]
            captured["routes"] = (workspace / "backend" / "routes.py").read_text()
            return [ProbeOutcome("vc-probe-runs", "passed", None)]

        monkeypatch.setattr(
            "squadops.capabilities.handlers.cycle.qa_test.run_probes", fake_run_probes
        )
        handler = QATestHandler()
        await handler.handle(
            mock_context,
            {
                "prd": "p",
                "resolved_config": {},
                "artifact_contents": {
                    "backend/routes.py": "PRE-REPAIR (has status_code=201)",
                    "backend/main.py": "app",
                },
                "retest_files": [
                    {
                        "filename": "backend/routes.py",
                        "content": "REPAIRED (dropped the 201)",
                    },
                    {
                        "filename": "backend/tests/test_runs.py",
                        "content": "def test_a():\n    assert True\n",
                    },
                ],
                "contract_probes": [
                    {
                        "id": "vc-probe-runs",
                        "subject": "backend",
                        "request": {"method": "POST", "path": "/runs", "json": {}},
                        "expect": {"status": 201},
                    }
                ],
            },
        )
        assert captured["probe_ids"] == ["vc-probe-runs"]
        # The probe workspace must hold the tree the repair produced — probing
        # the dispatch-time copy is exactly the pf-50 false green.
        assert captured["routes"] == "REPAIRED (dropped the 201)"


class TestPassingQaEvidenceReachesTheLedger:
    """#1271: a PASSING qa.test must hand its validation evidence to the run ledger.

    `normalize_task_checks` reads `outputs["validation_result"]["checks"]` and nothing
    else, so evidence the handler builds and does not place there is evidence the ledger
    never sees. On the qa surface it was placed on the failure branch only, so every
    passing qa task recorded nothing — and a re-dispatched task's PASSING rows could not
    supersede its earlier failing ones, which is what rejected 1.7.1 React roll 5
    (`cyc_ca02bed7fbb4`) on stale rows after the re-authored suite passed 8/8.

    #597 fixed exactly this on the dev surface and its comment recorded that "the qa
    handler has always populated this on success". That was not true, and stayed untrue
    for five weeks.
    """

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_a_passing_qa_task_carries_its_checks_in_outputs(
        self, _mock_run, mock_context, qa_inputs
    ):
        from squadops.cycles.verification_normalize import normalize_task_checks

        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        # `output_validation` is what a cycle's CRP defaults turn on; without it the
        # handler validates nothing and the question this test asks does not arise.
        inputs = {
            **qa_inputs,
            "resolved_config": {"output_validation": True},
            # Focused mode, as every cycle task runs (`m005-qa.test` in roll 5).
            "subtask_focus": "runs API suite",
            "expected_artifacts": ["tests/test_main.py", "tests/test_utils.py"],
        }
        result = await QATestHandler().handle(mock_context, inputs)

        assert result.success is True
        checks = (result.outputs.get("validation_result") or {}).get("checks") or []
        names = {row.get("check") for row in checks}
        assert "non_stub_files" in names, (
            "a passing qa task banked no validation rows — the ledger records nothing and "
            "its criteria cannot be credited"
        )
        recorded = normalize_task_checks(result.outputs, subject="task-run_x-m005-qa.test")
        assert {r.check_id for r in recorded} >= {"non_stub_files"}

    def test_recording_both_attempts_is_what_makes_the_run_acceptable(self):
        """The oracle, replayed from roll 5's own two stored evaluations
        (`art_b387885e1991` failed 6/8, `art_792d67a6dd27` passed 8/8, identities
        identical). Aggregation supersedes correctly when it SEES both — which is why the
        defect is upstream, in what the handler hands over, not in §6.5.
        """
        import json
        from pathlib import Path

        from squadops.cycles.verification_integrity import aggregate_verification
        from squadops.cycles.verification_normalize import normalize_task_checks

        replays = Path(__file__).resolve().parents[2] / "fixtures" / "roll_replays"
        subject = "task-run_b5db6a3e-m005-qa.test"

        def rows(name):
            doc = json.loads((replays / name).read_text(encoding="utf-8"))
            return normalize_task_checks(
                {"validation_result": {"checks": doc["evaluations"]}}, subject=subject
            )

        first = rows("1-7-1-react-roll-5-qa-attempt-1-typed-checks.json")
        second = rows("1-7-1-react-roll-5-qa-attempt-2-typed-checks.json")

        assert aggregate_verification([*first, *second]).verdict == "accepted"
        assert aggregate_verification(first).verdict == "rejected"

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_the_dev_and_qa_surfaces_agree_on_this(
        self, _mock_run, mock_context, build_inputs, qa_inputs
    ):
        """Parity, held by a test rather than by a comment.

        #597 fixed the dev surface and its comment asserted the qa surface already did
        the same. Nothing checked that, it was false, and the divergence cost 1.7.1 React
        roll 5. A third divergence needs a guard that fails, not a third comment.
        """
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        qa = await QATestHandler().handle(
            mock_context,
            {
                **qa_inputs,
                "resolved_config": {"output_validation": True},
                "subtask_focus": "runs API suite",
                "expected_artifacts": ["tests/test_main.py", "tests/test_utils.py"],
            },
        )
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_MULTI_FILE_RESPONSE),
        )
        dev = await DevelopmentDevelopHandler().handle(
            mock_context,
            {
                **build_inputs,
                "resolved_config": {"output_validation": True},
                "subtask_focus": "the source files",
                "expected_artifacts": ["src/main.py", "src/utils.py"],
            },
        )

        for role, result in (("qa", qa), ("dev", dev)):
            assert result.success is True, f"{role} did not pass — the premise is gone"
            checks = (result.outputs.get("validation_result") or {}).get("checks") or []
            assert checks, f"a passing {role} task banked no validation rows"


class TestTheRetainedCasesReachTheRedispatchedPrompt:
    """#1260, the other half: the executor threads the cases, and the prompt must show them.

    A carry nothing renders is a carry that changes nothing. Entered at
    `QATestHandler.handle` with a rendering request renderer, asserting on the prompt the
    model was actually sent.
    """

    _CASE = {
        "file": "__tests__/runs_api.test.ts",
        "title": "accepts optional fields (distance, pace, routeNotes, capacity)",
        "line": 214,
        "message": "expected 20 to be undefined",
    }

    def _renderer(self):
        """A renderer over the REAL template assets — the appendix is a managed asset
        (CLAUDE.md #448), so a stub returning canned prose would test nothing."""
        from adapters.prompts.factory import create_prompt_asset_source
        from squadops.prompts.renderer import RequestTemplateRenderer

        return RequestTemplateRenderer(create_prompt_asset_source(provider="filesystem"))

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_the_carried_cases_are_named_in_the_prompt(
        self, _mock_run, mock_context, qa_inputs
    ):
        mock_context.ports.request_renderer = self._renderer()
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        await QATestHandler().handle(
            mock_context,
            {
                **qa_inputs,
                "subtask_focus": "the runs suite",
                "expected_artifacts": ["tests/test_main.py"],
                "prior_failing_cases": [self._CASE],
            },
        )

        sent = mock_context.ports.llm.chat_stream_with_usage.await_args.args[0]
        prompt = "\n".join(str(m.content) for m in sent)
        assert "accepts optional fields (distance, pace, routeNotes, capacity)" in prompt
        assert "__tests__/runs_api.test.ts:214" in prompt
        assert "must still cover these" in prompt

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_a_first_attempt_carries_no_such_block(self, _mock_run, mock_context, qa_inputs):
        """The control: the appendix is presence-gated, so a first dispatch is byte-for-byte
        what it was before this change."""
        mock_context.ports.request_renderer = self._renderer()
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        await QATestHandler().handle(
            mock_context,
            {**qa_inputs, "subtask_focus": "the runs suite", "expected_artifacts": ["a.py"]},
        )
        sent = mock_context.ports.llm.chat_stream_with_usage.await_args.args[0]
        prompt = "\n".join(str(m.content) for m in sent)
        assert "CASES A PREVIOUS ATTEMPT EXPOSED" not in prompt


class TestTheFenceExampleNamesTheTasksOwnFile:
    """#1272: one placeholder token, one round.

    React roll 5 (`cyc_ca02bed7fbb4`): the qa role copied the fence-format example's
    literal `path/to/file` and emitted a correct suite at
    `path/backend/tests/test_runs.py`. Nothing expected that path, so every criterion
    naming the real one failed `file_not_found` and the round was spent on a suite that was
    already right. An example is an invitation to copy it.
    """

    def test_the_example_is_the_expected_artifact_not_a_placeholder(self):
        prompt = QATestHandler()._build_focused_prompt(
            {
                "subtask_focus": "the runs suite",
                "subtask_description": "pytest suite",
                "expected_artifacts": ["backend/tests/test_runs.py"],
            }
        )
        assert "```python:backend/tests/test_runs.py```" in prompt
        assert "path/to/file" not in prompt

    def test_a_task_naming_no_artifact_still_says_what_the_header_must_carry(self):
        prompt = QATestHandler()._build_focused_prompt(
            {"subtask_focus": "f", "subtask_description": "d", "expected_artifacts": []}
        )
        assert "path/to/file" not in prompt
        assert "the file's own path" in prompt


class TestThePlaceholderPrefixIsStrippedWhenItCannotBeRight:
    """#1272's backstop: the example is fixed, and a copied prefix is still recovered."""

    _BODY = "```python:%s\ndef test_ok(client):\n    assert True\n```\n"

    def test_a_copied_prefix_the_task_does_not_expect_is_stripped(self):
        from squadops.capabilities.handlers.fenced_parser import extract_fenced_files

        out = extract_fenced_files(
            self._BODY % "path/backend/tests/test_runs.py", ["backend/tests/test_runs.py"]
        )
        assert [f["filename"] for f in out] == ["backend/tests/test_runs.py"]

    def test_a_path_the_task_genuinely_expects_is_left_alone(self):
        """The control: `path/` is a legal directory name, and stripping one the task
        asked for would invent a different failure."""
        from squadops.capabilities.handlers.fenced_parser import extract_fenced_files

        out = extract_fenced_files(
            self._BODY % "path/backend/tests/test_runs.py",
            ["path/backend/tests/test_runs.py"],
        )
        assert [f["filename"] for f in out] == ["path/backend/tests/test_runs.py"]

    def test_nothing_is_stripped_when_the_task_expects_nothing_in_particular(self):
        """With no expected list there is nothing to say the prefix is wrong, so the
        backstop stays silent rather than guessing."""
        from squadops.capabilities.handlers.fenced_parser import extract_fenced_files

        out = extract_fenced_files(self._BODY % "path/backend/tests/test_runs.py", None)
        assert [f["filename"] for f in out] == ["path/backend/tests/test_runs.py"]

    def test_the_strip_is_reported(self, caplog):
        from squadops.capabilities.handlers.fenced_parser import extract_fenced_files

        with caplog.at_level("WARNING"):
            extract_fenced_files(
                self._BODY % "path/backend/tests/test_runs.py", ["backend/tests/test_runs.py"]
            )
        assert any("fence path placeholder" in m for m in caplog.messages)


class TestTheAssemblyNotesReachTheTestAuthor:
    """#1312 / H2: the consumer half of the contract that replaced `qa_handoff.md`.

    The handoff was required of the builder, checked by four surfaces, and read by
    nothing — so the builder was asked every cycle for a document whose only possible
    effect was to fail. Its replacement is optional and IS read, and these enter at
    `QATestHandler.handle` with a renderer over the real assets, asserting on the prompt
    the model was actually sent. A carry nothing renders is a carry that changes nothing.
    """

    _NOTES = {
        "content": (
            "The image runs as UID 1000 and /data must be writable by it; a read-only "
            "mount makes every write endpoint return 500."
        ),
        "artifact_id": "art_9f3c21ab77de",
    }

    def _renderer(self):
        from adapters.prompts.factory import create_prompt_asset_source
        from squadops.prompts.renderer import RequestTemplateRenderer

        return RequestTemplateRenderer(create_prompt_asset_source(provider="filesystem"))

    async def _prompt_for(self, mock_context, qa_inputs, extra):
        mock_context.ports.request_renderer = self._renderer()
        mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
            return_value=ChatMessage(role="assistant", content=LLM_TEST_FILE_RESPONSE),
        )
        await QATestHandler().handle(
            mock_context,
            {
                **qa_inputs,
                "subtask_focus": "the runs suite",
                "expected_artifacts": ["tests/test_main.py"],
                **extra,
            },
        )
        sent = mock_context.ports.llm.chat_stream_with_usage.await_args.args[0]
        return "\n".join(str(m.content) for m in sent)

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_the_notes_and_their_provenance_are_in_the_prompt(
        self, _mock_run, mock_context, qa_inputs
    ):
        prompt = await self._prompt_for(mock_context, qa_inputs, {"assembly_notes": self._NOTES})
        assert "read-only\nmount" in prompt or "read-only mount" in prompt
        assert "art_9f3c21ab77de" in prompt, (
            "the appendix must name the artifact it came from — a reader of the record "
            "cannot otherwise tell which emission the suite was written against"
        )

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_no_notes_renders_no_block(self, _mock_run, mock_context, qa_inputs):
        """The expected case, and the control: the file is optional, so most runs carry
        none and the prompt is byte-for-byte what it was."""
        prompt = await self._prompt_for(mock_context, qa_inputs, {})
        assert "ASSEMBLY NOTES FROM THE BUILDER" not in prompt

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_notes_without_provenance_render_nothing(
        self, _mock_run, mock_context, qa_inputs
    ):
        """Both halves or neither. Notes with no artifact id are exactly the stale-file
        risk H2 exists to exclude — the test author cannot tell a current note from one
        an earlier attempt wrote, and the record cannot say either."""
        prompt = await self._prompt_for(
            mock_context, qa_inputs, {"assembly_notes": {"content": "something"}}
        )
        assert "ASSEMBLY NOTES FROM THE BUILDER" not in prompt

    @patch(_RUN_TESTS_PATH, return_value=_MOCK_TEST_RESULT_PASSED)
    async def test_an_empty_notes_body_renders_nothing(self, _mock_run, mock_context, qa_inputs):
        """A heading over nothing tells the test author a fact exists and then shows none."""
        prompt = await self._prompt_for(
            mock_context,
            qa_inputs,
            {"assembly_notes": {"content": "   ", "artifact_id": "art_1"}},
        )
        assert "ASSEMBLY NOTES FROM THE BUILDER" not in prompt


async def test_a_luau_develop_response_with_no_fences_produces_its_files(
    mock_context, build_inputs
):
    """SIP-0118 S6, entered at ``DevelopmentDevelopHandler.handle``, the develop step's call. Bug
    caught: the handler parsing with something other than the tolerant parser, so S6's unfenced
    three-file change still fails the task on format."""
    from tests.unit.capabilities.test_fenced_parser import _S6_UNFENCED

    mock_context.ports.llm.chat_stream_with_usage = AsyncMock(
        return_value=ChatMessage(role="assistant", content=_S6_UNFENCED),
    )

    result = await DevelopmentDevelopHandler().handle(mock_context, build_inputs)

    assert result.success is True
    assert [a["name"] for a in result.outputs["artifacts"]] == [
        "src/Shared/Modules/Events.luau",
        "src/Server/Services/HarvestService.luau",
        "src/Server/Services/MarketService.luau",
    ]
