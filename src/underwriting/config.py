"""Typed, validated configuration from environment variables, with defaults in code.

Each setting is read from the environment variable of the same name in upper case, e.g.
``max_output_tokens`` from MAX_OUTPUT_TOKENS. Empty values count as unset. Set them in ``.env``
(see ``.env.example``) and load it into the shell.

The AWS region and credentials are not settings: boto3 reads them itself (AWS_DEFAULT_REGION and
your profile). The prompt and the risk bands are not settings either: they live in code, where
changes go through review and tests.
"""

from collections.abc import Mapping
from typing import Self

import pydantic


class Settings(pydantic.BaseModel):
    """Everything that may differ between environments. Loaded once, then read-only."""

    model_config = pydantic.ConfigDict(frozen=True)

    # The Bedrock model or inference profile, e.g. us.anthropic.claude-sonnet-...; required.
    bedrock_model_id: str
    # Asked once when the primary model fails, e.g. a us.openai... profile. Unset means no
    # fallback.
    fallback_model_id: str | None = None
    max_output_tokens: int = pydantic.Field(default=1000, gt=0)
    # Unset means the model's default.
    temperature: float | None = pydantic.Field(default=None, ge=0, le=1)
    llm_request_timeout_s: float = pydantic.Field(default=60.0, gt=0)

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Read each setting from its environment variable and validate it.

        Fails fast with a message that names missing variables but never prints values.
        """
        fields = cls.model_fields
        values = {name: environ[name.upper()] for name in fields if environ.get(name.upper())}
        missing = [
            name.upper()
            for name, field in fields.items()
            if field.is_required() and name not in values
        ]
        if missing:
            raise ValueError(f"Missing environment variables: {', '.join(missing)}")
        return cls.model_validate(values)
