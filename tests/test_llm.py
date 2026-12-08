import pytest

from underwriting.errors import InvalidLLMResponse, LLMError
from underwriting.llm import FallbackLLM
from underwriting.models import RiskAssessment

ASSESSMENT = RiskAssessment(
    risk_score=40, risk_factors=["one minor violation"], rationale="Moderate risk."
)
REQUEST = {"instructions": "Score the risk.", "prompt": "{}", "schema": RiskAssessment}


def _failing(message, error=LLMError):
    def llm(**request):
        raise error(message)

    return llm


def test_fallback_llm_returns_the_primary_answer_without_calling_the_fallback(
    fake_llm, exploding_llm
):
    response = FallbackLLM(fake_llm(ASSESSMENT), exploding_llm)(**REQUEST)

    assert (response.output, response.fallback_error) == (ASSESSMENT, None)


@pytest.mark.parametrize("error", [LLMError, InvalidLLMResponse])
def test_fallback_llm_sends_the_same_request_to_the_fallback_when_the_primary_fails(
    fake_llm, error
):
    fallback = fake_llm(ASSESSMENT)

    response = FallbackLLM(_failing("AccessDeniedException: no", error), fallback)(**REQUEST)

    assert response.output == ASSESSMENT
    assert fallback.calls == [REQUEST]


def test_fallback_llm_records_why_the_primary_failed(fake_llm):
    llm = FallbackLLM(_failing("ThrottlingException: slow down"), fake_llm(ASSESSMENT))

    assert llm(**REQUEST).fallback_error == "LLMError: ThrottlingException: slow down"


def test_fallback_llm_names_both_errors_when_both_fail():
    llm = FallbackLLM(_failing("primary is down"), _failing("fallback is down"))

    with pytest.raises(LLMError, match="primary is down.*fallback is down"):
        llm(**REQUEST)


def test_fallback_llm_does_not_hide_a_bug_behind_the_fallback(exploding_llm):
    llm = FallbackLLM(_failing("a bug, not an outage", ValueError), exploding_llm)

    with pytest.raises(ValueError):
        llm(**REQUEST)
