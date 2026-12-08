import pydantic
import pytest

from underwriting.config import Settings

MODEL_ID = "us.anthropic.claude-sonnet-test-v1:0"
FALLBACK_MODEL_ID = "us.openai.gpt-test-v1:0"


def test_settings_require_the_bedrock_model_id():
    with pytest.raises(ValueError, match="BEDROCK_MODEL_ID"):
        Settings.from_env({})


def test_settings_read_the_bedrock_model_id():
    assert Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID}).bedrock_model_id == MODEL_ID


def test_settings_fallback_model_is_optional():
    assert Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID}).fallback_model_id is None


def test_settings_read_the_fallback_model_id():
    environ = {"BEDROCK_MODEL_ID": MODEL_ID, "FALLBACK_MODEL_ID": FALLBACK_MODEL_ID}

    assert Settings.from_env(environ).fallback_model_id == FALLBACK_MODEL_ID


def test_settings_defaults():
    settings = Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID})

    assert (settings.max_output_tokens, settings.temperature, settings.llm_request_timeout_s) == (
        1000,
        None,
        60.0,
    )


def test_settings_read_every_value_from_its_upper_case_variable():
    environ = {
        "BEDROCK_MODEL_ID": MODEL_ID,
        "MAX_OUTPUT_TOKENS": "500",
        "TEMPERATURE": "0",
        "LLM_REQUEST_TIMEOUT_S": "30",
    }

    settings = Settings.from_env(environ)

    assert (settings.max_output_tokens, settings.temperature, settings.llm_request_timeout_s) == (
        500,
        0.0,
        30.0,
    )


def test_settings_empty_value_counts_as_unset():
    settings = Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID, "TEMPERATURE": ""})

    assert settings.temperature is None


@pytest.mark.parametrize(
    "variable", [("MAX_OUTPUT_TOKENS", "0"), ("TEMPERATURE", "1.5"), ("LLM_REQUEST_TIMEOUT_S", "0")]
)
def test_settings_reject_out_of_range_values(variable):
    name, value = variable

    with pytest.raises(pydantic.ValidationError):
        Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID, name: value})


def test_settings_are_read_only():
    settings = Settings.from_env({"BEDROCK_MODEL_ID": MODEL_ID})

    with pytest.raises(pydantic.ValidationError):
        settings.bedrock_model_id = "another-model"
