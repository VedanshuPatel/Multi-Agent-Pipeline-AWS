"""The LLM interface the agent depends on (the "port"), and a fallback between two of them.

The agent only ever sees ``LLM``. A concrete provider plugs in through an adapter (see
``bedrock_adapter.py``), wired in ``bootstrap.py``. Nothing here imports a provider SDK.
"""

import dataclasses
from dataclasses import dataclass
from typing import Protocol

import pydantic

from underwriting.errors import LLMError


@dataclass(frozen=True)
class Usage:
    """Token counts the provider reported for one call."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class LLMResponse:
    """One model answer: the parsed output, its token usage and the model that produced it.

    ``fallback_error`` says why the primary model failed when a fallback model answered.
    """

    output: pydantic.BaseModel
    usage: Usage
    model: str
    fallback_error: str | None = None


class LLM(Protocol):
    """What the agent depends on: instructions + prompt in, a schema-shaped answer out."""

    def __call__(
        self, *, instructions: str, prompt: str, schema: type[pydantic.BaseModel]
    ) -> LLMResponse: ...


class FallbackLLM:
    """Asks the primary model; if that fails with an ``LLMError`` (the provider refused,
    throttled after its retries, timed out, or answered in the wrong shape), asks the fallback
    once with the same request. Any other exception is a bug and is not retried."""

    def __init__(self, primary: LLM, fallback: LLM) -> None:
        self.primary = primary
        self.fallback = fallback

    def __call__(
        self, *, instructions: str, prompt: str, schema: type[pydantic.BaseModel]
    ) -> LLMResponse:
        request = {"instructions": instructions, "prompt": prompt, "schema": schema}
        try:
            return self.primary(**request)
        except LLMError as primary_error:
            reason = f"{type(primary_error).__name__}: {primary_error}"
            try:
                response = self.fallback(**request)
            except LLMError as fallback_error:
                raise LLMError(
                    f"primary failed ({reason}); fallback failed "
                    f"({type(fallback_error).__name__}: {fallback_error})"
                ) from fallback_error
            return dataclasses.replace(response, fallback_error=reason)
