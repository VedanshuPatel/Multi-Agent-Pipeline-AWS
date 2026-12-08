"""Adapter from Amazon Bedrock's Converse API to the ``LLM`` interface; the only module that
talks to Bedrock.

Structured output comes from forced tool use: the request offers one tool whose input schema is
the answer's schema and requires the model to call it, so the answer arrives as the tool's
input. Pydantic then validates it, so a malformed answer never reaches the agent.

Bedrock authenticates with the caller's IAM credentials, so there is no API key anywhere. SDK
errors become domain errors, so the agent never depends on botocore.
"""

import pydantic
from botocore.exceptions import BotoCoreError, ClientError

from underwriting.errors import InvalidLLMResponse, LLMError
from underwriting.llm import LLMResponse, Usage


class BedrockAdapter:
    """Calls one Bedrock model (or inference profile) through ``client.converse``."""

    def __init__(
        self,
        client,
        model_id: str,
        *,
        max_output_tokens: int = 1000,
        temperature: float | None = None,
    ) -> None:
        self.client = client
        self.model_id = model_id
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature

    def __call__(
        self, *, instructions: str, prompt: str, schema: type[pydantic.BaseModel]
    ) -> LLMResponse:
        inference = {"maxTokens": self.max_output_tokens}
        if self.temperature is not None:  # unset means the model's default
            inference["temperature"] = self.temperature
        tool = {
            "name": schema.__name__,
            "description": f"Record your answer as a {schema.__name__}.",
            "inputSchema": {"json": schema.model_json_schema()},
        }
        try:
            response = self.client.converse(
                modelId=self.model_id,
                system=[{"text": instructions}],
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig=inference,
                toolConfig={
                    "tools": [{"toolSpec": tool}],
                    "toolChoice": {"tool": {"name": schema.__name__}},
                },
            )
        except (ClientError, BotoCoreError) as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc
        output = _parse(response, schema)
        usage = response["usage"]
        return LLMResponse(
            output=output,
            usage=Usage(input_tokens=usage["inputTokens"], output_tokens=usage["outputTokens"]),
            model=self.model_id,
        )


def _parse(response: dict, schema: type[pydantic.BaseModel]) -> pydantic.BaseModel:
    """The forced tool call's input, validated against ``schema``."""
    content = response["output"]["message"]["content"]
    calls = [block["toolUse"] for block in content if "toolUse" in block]
    if not calls:
        raise InvalidLLMResponse(
            f"response carried no {schema.__name__} (stop reason {response.get('stopReason')})"
        )
    try:
        return schema.model_validate(calls[0]["input"])
    except pydantic.ValidationError as exc:
        raise InvalidLLMResponse(f"output does not match {schema.__name__}: {exc}") from exc
