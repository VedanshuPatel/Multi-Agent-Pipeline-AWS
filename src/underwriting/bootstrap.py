"""Composition root: the one place that turns ``Settings`` into concrete objects.

Swapping the model provider is a change here only: the on-prem deployment replaces the Bedrock
adapter with an Ollama one, and the agent never notices.
"""

import boto3
from botocore.config import Config

from underwriting.bedrock_adapter import BedrockAdapter
from underwriting.config import Settings
from underwriting.llm import LLM, FallbackLLM


def build_llm(settings: Settings) -> LLM:
    """The primary model on Amazon Bedrock and, if one is configured, the fallback model,
    asked once when the primary fails.

    Both share one client: throttling and server errors are retried by boto3 itself
    (standard mode, three attempts in all) before the fallback is tried.
    """
    client = boto3.client(
        "bedrock-runtime",
        config=Config(
            retries={"mode": "standard", "total_max_attempts": 3},
            read_timeout=settings.llm_request_timeout_s,
        ),
    )

    def adapter(model_id: str) -> BedrockAdapter:
        return BedrockAdapter(
            client,
            model_id,
            max_output_tokens=settings.max_output_tokens,
            temperature=settings.temperature,
        )

    primary = adapter(settings.bedrock_model_id)
    if not settings.fallback_model_id:
        return primary
    return FallbackLLM(primary, adapter(settings.fallback_model_id))
