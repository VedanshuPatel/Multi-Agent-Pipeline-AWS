"""The rules a model can't override: the score's range and the risk level it maps to."""

from underwriting.errors import InvalidLLMResponse

RISK_BANDS = ((65, "high"), (35, "medium"), (0, "low"))  # lowest score of each band


def check_risk_score(score: int) -> None:
    if not 0 <= score <= 100:
        raise InvalidLLMResponse(f"risk_score {score} is outside 0-100")


def risk_level(score: int) -> str:
    """Assigned by code from the score, so the level can never contradict it."""
    return next(level for lowest, level in RISK_BANDS if score >= lowest)
