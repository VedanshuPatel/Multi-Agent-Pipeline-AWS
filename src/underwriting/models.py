"""What the risk scoring LLM must return.

The provider is made to answer in this schema (structured output); code then checks the values
(``guardrails``). Facts that code can compute itself, such as the risk level, are not here.
"""

import pydantic


class RiskAssessment(pydantic.BaseModel):
    """The risk-scoring LLM's assessment of the applicant's risk of future claims.

    There is deliberately no ``risk_level`` here: code derives it from the score
    (``guardrails.risk_level``), so the level can never contradict the score.

    Attributes:
        risk_score: An integer from 0 (lowest risk) to 100 (highest). Recent major violations
            (DUI, DWI, reckless driving) and at-fault claims weigh most; a driver under 25, a
            short licensing history and a high-performance or high-theft vehicle weigh
            moderately; a long clean history lowers it. Code rejects a score outside 0-100
            with ``InvalidLLMResponse``, then assigns the level: low below 35, medium 35-64,
            high 65 and above.
        risk_factors: The specific facts that moved the score up or down, e.g. "DUI on
            2025-09-12" or "20 years licensed with a clean record". They make the score
            explainable to a human reviewer.
        rationale: Two or three sentences on how the factors combine into the score.
    """

    risk_score: int
    risk_factors: list[str]
    rationale: str
