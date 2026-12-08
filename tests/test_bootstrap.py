import pytest

from underwriting.bedrock_adapter import BedrockAdapter
from underwriting.bootstrap import build_llm
from underwriting.config import Settings
from underwriting.llm import FallbackLLM

MODEL_ID = "us.anthropic.claude-sonnet-test-v1:0"
FALLBACK_MODEL_ID = "us.openai.gpt-test-v1:0"


def _build(monkeypatch, **settings):
    # Building a client needs a region and looks up credentials. Fake keys, as in the other
    # tests, stop that lookup at the environment: it never reads your profile or contacts AWS.
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    return build_llm(
        Settings(
            bedrock_model_id=MODEL_ID,
            max_output_tokens=500,
            temperature=0.0,
            llm_request_timeout_s=30,
            **settings,
        )
    )


@pytest.fixture
def llm(monkeypatch):
    return _build(monkeypatch)


@pytest.fixture
def with_fallback(monkeypatch):
    return _build(monkeypatch, fallback_model_id=FALLBACK_MODEL_ID)


# ---------- without a fallback: the Bedrock adapter alone ----------
def test_build_llm_returns_the_bedrock_adapter(llm):
    assert isinstance(llm, BedrockAdapter)


def test_build_llm_calls_the_configured_model_with_its_settings(llm):
    assert (llm.model_id, llm.max_output_tokens, llm.temperature) == (MODEL_ID, 500, 0.0)


def test_build_llm_uses_a_bedrock_runtime_client(llm):
    assert llm.client.meta.service_model.service_name == "bedrock-runtime"


def test_build_llm_client_makes_three_attempts_in_all(llm):
    retries = llm.client.meta.config.retries

    assert (retries["mode"], retries["total_max_attempts"]) == ("standard", 3)


def test_build_llm_client_times_out_as_configured(llm):
    assert llm.client.meta.config.read_timeout == 30


# ---------- with a fallback: the primary, then the fallback model ----------
def test_build_llm_with_a_fallback_tries_the_primary_model_then_the_fallback(with_fallback):
    assert isinstance(with_fallback, FallbackLLM)
    assert (with_fallback.primary.model_id, with_fallback.fallback.model_id) == (
        MODEL_ID,
        FALLBACK_MODEL_ID,
    )


def test_build_llm_fallback_has_the_same_settings_and_client_as_the_primary(with_fallback):
    primary, fallback = with_fallback.primary, with_fallback.fallback

    assert (fallback.max_output_tokens, fallback.temperature) == (500, 0.0)
    assert fallback.client is primary.client
