"""Unit tests for LLM domain models."""

import pytest

from squadops.llm.models import ChatMessage, LLMRequest, LLMResponse, queue_seconds


class TestLLMRequest:
    """Tests for LLMRequest dataclass."""

    def test_request_is_frozen(self):
        request = LLMRequest(prompt="Hello")
        with pytest.raises(AttributeError):
            request.prompt = "Modified"  # type: ignore


class TestLLMResponse:
    """Tests for LLMResponse dataclass."""

    def test_response_is_frozen(self):
        response = LLMResponse(text="Hello", model="llama3.2")
        with pytest.raises(AttributeError):
            response.text = "Modified"  # type: ignore


class TestChatMessage:
    """Tests for ChatMessage dataclass."""

    def test_chat_message_roles(self):
        for role in ["system", "user", "assistant"]:
            msg = ChatMessage(role=role, content="test")
            assert msg.role == role

    def test_chat_message_is_frozen(self):
        msg = ChatMessage(role="user", content="Hello")
        with pytest.raises(AttributeError):
            msg.content = "Modified"  # type: ignore


@pytest.mark.parametrize(
    ("first_token", "prefill", "load", "waited"),
    [
        (90.0, 4.0, None, 86.0),
        (90.0, 4.0, 20.0, 66.0),
        (3.99, 4.0, None, 0.0),
        (90.0, None, None, None),
        (None, 4.0, None, None),
    ],
    ids=["waited", "loaded-first", "two-clocks", "prefill-untimed", "no-token"],
)
def test_a_calls_wait_is_what_its_own_prompt_doesnt_account_for(first_token, prefill, load, waited):
    """#3356. Bugs caught: a model's load read as a queue, a negative wait from two clocks, or a
    long prompt on an engine that times no prefill read as a long queue."""
    message = ChatMessage(
        role="assistant",
        content="hi",
        first_token_seconds=first_token,
        prompt_eval_seconds=prefill,
        load_seconds=load,
    )

    assert queue_seconds(message) == waited
