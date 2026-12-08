import pytest

from underwriting import guardrails
from underwriting.errors import InvalidLLMResponse


@pytest.mark.parametrize("score", [-1, 101], ids=["below-0", "above-100"])
def test_check_risk_score_outside_range_raises_invalid_llm_response(score):
    with pytest.raises(InvalidLLMResponse, match="risk_score"):
        guardrails.check_risk_score(score)


@pytest.mark.parametrize("score", [0, 100], ids=["lowest-0", "highest-100"])
def test_check_risk_score_at_range_bound_passes(score):
    assert guardrails.check_risk_score(score) is None


@pytest.mark.parametrize(
    ("score", "level"),
    [(0, "low"), (34, "low"), (35, "medium"), (64, "medium"), (65, "high"), (100, "high")],
    ids=["0-low", "34-low", "35-medium", "64-medium", "65-high", "100-high"],
)
def test_risk_level_follows_score_bands(score, level):
    assert guardrails.risk_level(score) == level
