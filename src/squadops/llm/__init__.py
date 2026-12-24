"""LLM domain layer.

Provides domain models and services for LLM operations:
- LLMRequest, LLMResponse: Request/response models for text generation
- ChatMessage: Model for conversational interactions

Part of SIP-0.8.7 Infrastructure Ports Migration.
"""

from squadops.llm.exceptions import (
    LLMCallCutError,
    LLMConnectionError,
    LLMContextOverflowError,
    LLMError,
    LLMModelNotFoundError,
    LLMRateLimitError,
    LLMServerAwayError,
    LLMTimeoutError,
    LLMUnreachableError,
)
from squadops.llm.models import ChatMessage, LLMRequest, LLMResponse

__all__ = [
    "ChatMessage",
    "LLMCallCutError",
    "LLMConnectionError",
    "LLMContextOverflowError",
    "LLMError",
    "LLMModelNotFoundError",
    "LLMRateLimitError",
    "LLMRequest",
    "LLMResponse",
    "LLMServerAwayError",
    "LLMTimeoutError",
    "LLMUnreachableError",
]
