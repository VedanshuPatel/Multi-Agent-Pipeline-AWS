"""The errors the agent raises on purpose, so callers never depend on a provider SDK."""


class LLMError(Exception):
    """An LLM call failed: the provider refused it, timed out or could not be reached."""


class InvalidLLMResponse(LLMError):
    """The model answered, but the answer is missing, malformed or breaks a guardrail."""
