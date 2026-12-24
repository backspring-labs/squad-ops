"""LLM domain exceptions.

Domain-prefixed exceptions to avoid collision with Python built-ins.
Part of SIP-0.8.7 Infrastructure Ports Migration.
"""


class LLMError(Exception):
    """Base exception for LLM operations."""

    pass


class LLMConnectionError(LLMError):
    """Failed to connect to LLM provider."""

    pass


class LLMUnreachableError(LLMConnectionError):
    """Nothing answers at the provider's address, so the provider never had the call (#3799)."""


#: The ``reason`` a task's ``infrastructure_block`` gives when its model server stayed away, and the
#: ``failure_classification`` of the run that ends on it (#3799).
MODEL_SERVER_AWAY = "model_server_away"


class LLMServerAwayError(LLMUnreachableError):
    """The provider stayed away for as long as a cycle's call waits for it (#3799). Infrastructure,
    never the work product's failure: the run ends on :meth:`evidence`."""

    def __init__(self, message: str, *, waited_seconds: float):
        super().__init__(f"{message}, away for {waited_seconds:.0f} s")
        self.waited_seconds = waited_seconds

    def evidence(self) -> dict[str, int | str | None]:
        return {
            "reason": MODEL_SERVER_AWAY,
            "waited_seconds": round(self.waited_seconds),
            "message": str(self),
        }


class LLMCallCutError(LLMConnectionError):
    """The provider went away with the call in hand: the connection was lost, or the answer stopped
    before its end (#3799). What arrived is no answer."""


class LLMTimeoutError(LLMError):
    """LLM request timed out."""

    pass


class LLMModelNotFoundError(LLMError):
    """Requested model not found or not available."""

    pass


class LLMRateLimitError(LLMError):
    """Rate limit exceeded."""

    pass


class LLMContextOverflowError(LLMError):
    """The prompt did not fit the window the server serves (SIP-0111 §5.2).

    Infrastructure, never the work product's failure: the same prompt fails the same way, so it
    is not retried, and no repair can fix it. The prompt-size guard reads the registry's window,
    so an overflow means the registry and the server disagree, which is a deploy defect. The
    task is held (``TaskOutcome.BLOCKED``) with :meth:`evidence`.
    """

    def __init__(
        self, message: str, *, served_window: int | None = None, prompt_tokens: int | None = None
    ):
        super().__init__(message)
        self.served_window = served_window
        self.prompt_tokens = prompt_tokens

    def evidence(self) -> dict[str, int | str | None]:
        return {
            "reason": "context_overflow",
            "served_window": self.served_window,
            "prompt_tokens": self.prompt_tokens,
            "message": str(self),
        }
