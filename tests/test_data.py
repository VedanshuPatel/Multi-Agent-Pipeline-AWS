"""Guards on the test cases: each is exactly what the risk scoring agent reads in the pipeline."""

import json
from datetime import date
from pathlib import Path

import pytest

CASES_DIR = Path(__file__).resolve().parents[1] / "data" / "cases"
CASE_FILES = sorted(CASES_DIR.glob("*.json"))
# What the Week 8 intake and enrichment agents wrote: the risk scoring agent's two inputs.
INTAKE_KEYS = {
    "applicant_name",
    "date_of_birth",
    "license_number",
    "years_licensed",
    "vehicle_year",
    "vehicle_make",
    "vehicle_model",
    "vehicle_vin",
    "annual_mileage",
    "disclosed_violations",
    "disclosed_claims",
    "application_date",
    "age",
    "missing_fields",
    "input_flags",
}
ENRICHMENT_KEYS = {
    "record_found",
    "license_status",
    "violations",
    "claims",
    "vehicle",
    "undisclosed_items",
    "summary",
}


def _load(path):
    return json.loads(path.read_text())


def test_cases_are_the_three_week_8_profiles():
    assert [path.stem for path in CASE_FILES] == ["APP-1001", "APP-1002", "APP-1003"]


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda path: path.stem)
def test_case_holds_only_case_id_intake_and_enrichment(path):
    # No expected score or decision: the model can never see an answer.
    assert set(_load(path)) == {"case_id", "intake", "enrichment"}


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda path: path.stem)
def test_case_file_is_named_after_its_case_id(path):
    assert _load(path)["case_id"] == path.stem


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda path: path.stem)
def test_case_intake_has_every_intake_field(path):
    assert set(_load(path)["intake"]) == INTAKE_KEYS


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda path: path.stem)
def test_case_enrichment_has_every_enrichment_field(path):
    assert set(_load(path)["enrichment"]) == ENRICHMENT_KEYS


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda path: path.stem)
def test_case_age_matches_date_of_birth_on_application_date(path):
    intake = _load(path)["intake"]
    born = date.fromisoformat(intake["date_of_birth"])
    on = date.fromisoformat(intake["application_date"])

    age = on.year - born.year - ((on.month, on.day) < (born.month, born.day))

    assert intake["age"] == age
