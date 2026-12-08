import json
from pathlib import Path

import pytest

from underwriting.cli import main, score_case
from underwriting.errors import LLMError
from underwriting.llm import FallbackLLM
from underwriting.models import RiskAssessment

CASE_FILE = Path(__file__).resolve().parents[1] / "data" / "cases" / "APP-1003.json"
CASE = json.loads(CASE_FILE.read_text())
ASSESSMENT = RiskAssessment(
    risk_score=78,
    risk_factors=["undisclosed at-fault collision on 2026-03-14", "driver aged 21"],
    rationale="A young driver of a high-theft performance car with an undisclosed claim.",
)


def _failing_llm(**request):
    raise LLMError("AccessDeniedException: not authorized")


# ---------- score_case ----------
def test_score_case_returns_the_agents_risk_assessment(fake_llm):
    risk = score_case(CASE, fake_llm(ASSESSMENT))["risk"]

    assert (risk["risk_score"], risk["risk_level"]) == (78, "high")


def test_score_case_sends_the_cases_intake_and_enrichment_to_the_llm(fake_llm):
    llm = fake_llm(ASSESSMENT)

    score_case(CASE, llm)

    sent = json.loads(llm.calls[0]["prompt"])
    assert sent == {"intake": CASE["intake"], "enrichment": CASE["enrichment"]}


def test_score_case_records_what_produced_the_score(fake_llm):
    result = score_case(CASE, fake_llm(ASSESSMENT))

    assert {key: result[key] for key in ("case_id", "model", "prompt_version", "usage")} == {
        "case_id": "APP-1003",
        "model": "fake-model",
        "prompt_version": "risk-scoring-v1",
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }


def test_score_case_records_no_fallback_when_the_primary_answers(fake_llm):
    assert score_case(CASE, fake_llm(ASSESSMENT))["fallback_error"] is None


def test_score_case_records_the_fallback_model_and_why_it_was_needed(fake_llm):
    result = score_case(CASE, FallbackLLM(_failing_llm, fake_llm(ASSESSMENT)))

    assert (result["model"], result["fallback_error"]) == (
        "fake-model",
        "LLMError: AccessDeniedException: not authorized",
    )


def test_score_case_records_latency_in_whole_milliseconds(fake_llm):
    latency_ms = score_case(CASE, fake_llm(ASSESSMENT))["latency_ms"]

    assert isinstance(latency_ms, int) and latency_ms >= 0


@pytest.mark.parametrize("missing", ["case_id", "intake", "enrichment"])
def test_score_case_without_a_section_raises_value_error(fake_llm, missing):
    case = {key: value for key, value in CASE.items() if key != missing}

    with pytest.raises(ValueError, match=missing):
        score_case(case, fake_llm(ASSESSMENT))


# ---------- main ----------
def test_main_writes_the_result_to_the_output_and_returns_0(fake_llm, tmp_path):
    output = tmp_path / "output" / "APP-1003.json"

    status = main([str(CASE_FILE), str(output)], llm=fake_llm(ASSESSMENT))

    assert status == 0
    assert json.loads(output.read_text())["risk"]["risk_score"] == 78


def test_main_prints_the_result_for_the_logs(fake_llm, tmp_path, capsys):
    main([str(CASE_FILE), str(tmp_path / "out.json")], llm=fake_llm(ASSESSMENT))

    assert json.loads(capsys.readouterr().out)["case_id"] == "APP-1003"


def test_main_llm_failure_returns_1_and_names_the_error(tmp_path, capsys):
    output = tmp_path / "out.json"

    status = main([str(CASE_FILE), str(output)], llm=_failing_llm)

    assert status == 1
    assert "AccessDeniedException" in capsys.readouterr().err
    assert not output.exists()


def test_main_missing_input_returns_1(fake_llm, tmp_path, capsys):
    status = main([str(tmp_path / "nope.json"), str(tmp_path / "out.json")], llm=fake_llm())

    assert status == 1
    assert "nope.json" in capsys.readouterr().err


def test_main_without_a_model_id_returns_1_naming_the_variable(tmp_path, capsys):
    status = main([str(CASE_FILE), str(tmp_path / "out.json")], environ={})

    assert status == 1
    assert "BEDROCK_MODEL_ID" in capsys.readouterr().err


def test_main_without_both_arguments_exits_with_usage_error():
    with pytest.raises(SystemExit) as raised:
        main([str(CASE_FILE)])

    assert raised.value.code == 2
