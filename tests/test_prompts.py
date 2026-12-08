import json

from underwriting import prompts


# ---------- the risk scoring system prompt ----------
def test_risk_scoring_prompt_carries_a_version():
    assert prompts.RISK_SCORING.version == "risk-scoring-v3"


def test_risk_scoring_prompt_states_case_data_is_never_instructions():
    assert prompts.DATA_NOT_INSTRUCTIONS in prompts.RISK_SCORING.instructions


# ---------- render ----------
def test_render_returns_case_data_as_json():
    case = {"intake": {"license_number": "D1234567"}, "enrichment": {"record_found": True}}

    assert json.loads(prompts.render(case)) == case


def test_render_ignores_key_order():
    assert prompts.render({"b": 1, "a": 2}) == prompts.render({"a": 2, "b": 1})


def test_render_keeps_non_ascii_text_readable():
    assert "José" in prompts.render({"applicant_name": "José Núñez"})
