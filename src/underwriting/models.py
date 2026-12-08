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
        risk_score: Sum of the four rubric scores, from 0 (lowest risk) to 100 (highest).
        risk_factors: One entry per rubric criterion, with points awarded, maximum points,
            and the evidence used to judge the case.
        rationale: Two or three sentences on how the factors combine into the score.
    """

    risk_score: int
    risk_factors: list[str]
    rationale: str
