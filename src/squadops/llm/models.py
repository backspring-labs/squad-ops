"""LLM domain models.

Frozen dataclasses for LLM requests, responses, and chat messages.
Part of SIP-0.8.7 Infrastructure Ports Migration.
"""

from dataclasses import dataclass


class ReasoningLevel:
    """How much reasoning a generation asks for — the port's vocabulary (#927).

    A level, never a provider's switch. Ollama maps it onto ``think``, an
    OpenAI-compatible surface onto whichever dial the model exposes (a toggle or
    an effort), and a provider with no control accepts it and sends nothing. It
    is a *request*, not a guarantee: an adapter maps down to what its wire can
    express and never fails a call over it.

    ``NONE`` is the level for a transcription — an output the prompt already
    determines (filling scaffold slots, a verdict from evidence, a stored
    report). The graded levels are for an argument — an output that chooses
    (authoring a design, analysing a failure). The capability declares which it
    is; see ``squadops.capabilities.reasoning_policy``.
    """

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


REASONING_LEVELS: frozenset[str] = frozenset(
    {ReasoningLevel.NONE, ReasoningLevel.LOW, ReasoningLevel.MEDIUM, ReasoningLevel.HIGH}
)


class Termination:
    """How a generation ended, as the provider reported it (SIP-0111 §5.2): the port's
    vocabulary, which each adapter maps its own stop reason onto. ``None`` on a response means
    the provider reported none, and the cap is then read from the token count.

    ``LENGTH`` says only that the completion budget was reached. It never discards output by
    itself: what is kept is decided by the content (#2149)."""

    STOP = "stop"
    LENGTH = "length"


@dataclass(frozen=True)
class LLMRequest:
    """Request for LLM text generation.

    Immutable request specification for LLMPort.generate().
    """

    prompt: str
    model: str | None = None
    temperature: float = 0.7
    #: #901: temperature's documented pair. Defaults to None rather than to a value —
    #: a number here would be a third configuration nobody chose, where None leaves the
    #: model's own tuned default in place. ``temperature`` keeps its historical 0.7.
    top_p: float | None = None
    max_tokens: int = 4000
    format: str | None = None  # "json" for structured output
    timeout_seconds: float = 180.0
    reasoning: str | None = None  # a ReasoningLevel; None = the provider's own default
    #: SIP-0111 §5.1: the sampler's seed, so repeated generations are independent draws a
    #: replay can name. Sent only where ``LLMCapability.SEED`` is declared; refused elsewhere.
    seed: int | None = None
    #: SIP-0111 §5.1: a cap on reasoning tokens, separate from ``max_tokens``. Sent only where
    #: ``LLMCapability.THINKING_BUDGET`` is declared; refused elsewhere.
    thinking_budget: int | None = None


@dataclass(frozen=True)
class LLMResponse:
    """Response from LLM text generation.

    Immutable response from LLMPort.generate().
    """

    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    tokens_per_second: float | None = None
    # Reasoning tokens counted separately from content, when the provider reports them
    # (``thinking_tokens: True``). None = not reported; never zero-filled (#410, #1159).
    reasoning_tokens: int | None = None
    #: #410: the reasoning/thinking TEXT the provider returned, when it returns it
    #: separately from the answer. ``reasoning_tokens`` says how much was paid for;
    #: this is what was bought. ``None`` = the provider reported none (either it does
    #: not separate the channel, or none was produced) — never "" for absent, so a
    #: model that thought and returned an empty channel stays distinguishable from one
    #: that did not think at all.
    reasoning_text: str | None = None
    #: #2204: seconds the provider spent reading the prompt (prefill), and loading the model
    #: before it, when it reports them (Ollama's ``prompt_eval_duration``, ``load_duration``).
    #: Decode speed alone hides prefill, which is the larger cost on a long prompt.
    prompt_eval_seconds: float | None = None
    load_seconds: float | None = None
    #: #3356: seconds from sending the request to the first token that came back, of the reasoning
    #: or the answer, as the adapter timed them on its own stream. ``None`` for a call that wasn't
    #: streamed, and for one that produced no token.
    first_token_seconds: float | None = None
    #: SIP-0111 §5.2: a :class:`Termination`, or None when the provider reported none.
    termination: str | None = None
    #: #3499: the output budget (``max_tokens``) the request carried, which its token count is read
    #: against. ``None`` where it carried none, and the provider's own limit applied.
    output_budget: int | None = None


def queue_seconds(usage: object) -> float | None:
    """What a call waited on the engine before its first token, beyond the reading of its own
    prompt (#3356): the time to its first token, less the prefill and the model load the provider
    timed itself. ``usage`` is any object with those fields (``LLMResponse``, ``ChatMessage``).

    No engine here reports a request's wait, so it is derived, and it holds everything of that
    span the engine didn't count as this request's reading: the wait for a lane, and, where two
    requests share an engine, the other's rounds between two steps of this one's prompt.

    ``None`` when the provider timed no prefill: a long wait can't then be told from a long
    prompt. Never below zero, since the two clocks are the engine's and ours."""
    first, prefill, load = (
        value if isinstance(value := getattr(usage, name, None), int | float) else None
        for name in ("first_token_seconds", "prompt_eval_seconds", "load_seconds")
    )
    if first is None or prefill is None:
        return None
    return max(0.0, first - prefill - (load or 0.0))


@dataclass(frozen=True)
class ModelInfo:
    """A model the provider can serve, with whatever metadata it supplies.

    Returned by ``LLMPort.list_available_models()``. The optional fields are
    genuinely optional: a provider that cannot report size or modification time
    leaves them ``None`` rather than fabricating a value, so a caller can tell
    "not reported" from "zero" (#572's honesty rule applied to metadata).
    """

    name: str
    size_bytes: int | None = None
    modified_at: str | None = None
    #: #1720: the content digest of the weights served under ``name``. A model re-pulled under
    #: the same tag keeps its name and changes this; ``None`` when the provider reports none.
    digest: str | None = None


@dataclass(frozen=True)
class ChatMessage:
    """Chat message for conversational LLM interactions.

    Used with LLMPort.chat() for multi-turn conversations.
    """

    role: str  # "system", "user", "assistant"
    content: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    tokens_per_second: float | None = None
    reasoning_tokens: int | None = None  # see LLMResponse.reasoning_tokens
    reasoning_text: str | None = None  # see LLMResponse.reasoning_text (#410)
    prompt_eval_seconds: float | None = None  # see LLMResponse.prompt_eval_seconds (#2204)
    load_seconds: float | None = None  # see LLMResponse.load_seconds (#2204)
    first_token_seconds: float | None = None  # see LLMResponse.first_token_seconds (#3356)
    termination: str | None = None  # see LLMResponse.termination (SIP-0111 §5.2)
    output_budget: int | None = None  # see LLMResponse.output_budget (#3499)
