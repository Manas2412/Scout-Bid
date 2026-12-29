"""Provider-agnostic LLM interface (Phase 2, Increment 2 part B).

One small seam so the rest of the app never imports a provider SDK. Callers
depend on ``LLMClient``; ``bedrock.BedrockLLMClient`` implements it. Any failure
is normalized to ``LLMError`` so the enrichment layer can isolate it and fall
back to the deterministic path (mirrors the connectors' failure isolation).
"""

from __future__ import annotations

from typing import Protocol


class LLMError(Exception):
    """Raised when an LLM call fails (network, throttle, or bad response)."""


class LLMClient(Protocol):
    """A minimal text-completion client."""

    def complete(self, prompt: str, *, max_tokens: int, temperature: float) -> str:
        """Return the model's text completion for a single user prompt.

        Implementations must raise :class:`LLMError` on any failure.
        """
        ...
