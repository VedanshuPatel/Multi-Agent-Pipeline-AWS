"""The Bedrock adapter, against a real bedrock-runtime client whose calls are stubbed.

botocore's Stubber checks every request against the Converse API's own model, so a misspelled
or misplaced parameter fails here, without any network call.
"""

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.stub import ANY, Stubber

from underwriting.bedrock_adapter import BedrockAdapter
from underwriting.errors import InvalidLLMResponse, LLMError
from underwriting.models import RiskAssessment

MODEL_ID = "us.anthropic.claude-sonnet-test-v1:0"
ANSWER = {
    "risk_score": 22,
    "risk_factors": ["20 years licensed with a clean record"],
    "rationale": "Experienced driver with no violations or claims.",
}


def _converse_response(content, input_tokens=900, output_tokens=150):
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": "tool_use",
        "usage": {
            "inputTokens": input_tokens,
            "outputTokens": output_tokens,
            "totalTokens": input_tokens + output_tokens,
        },
        "metrics": {"latencyMs": 1200},
    }


def _tool_use(tool_input):
    return {"toolUse": {"toolUseId": "tooluse_1", "name": "RiskAssessment", "input": tool_input}}


@pytest.fixture
def bedrock():
    client = boto3.client(
        "bedrock-runtime",
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def _ask(client, **options):
    adapter = BedrockAdapter(client, MODEL_ID, **options)
    return adapter(instructions="Score the risk.", prompt='{"case": 1}', schema=RiskAssessment)


def _expect(stubber, content, **params):
    expected = {
        "modelId": ANY,
        "system": ANY,
        "messages": ANY,
        "inferenceConfig": ANY,
        "toolConfig": ANY,
    } | params
    stubber.add_response("converse", _converse_response(content), expected)


# ---------- the request ----------
def test_bedrock_adapter_calls_the_configured_model(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)], modelId=MODEL_ID)

    _ask(client)


def test_bedrock_adapter_sends_instructions_as_system_prompt(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)], system=[{"text": "Score the risk."}])

    _ask(client)


def test_bedrock_adapter_sends_prompt_as_the_user_message(bedrock):
    client, stubber = bedrock
    _expect(
        stubber,
        [_tool_use(ANSWER)],
        messages=[{"role": "user", "content": [{"text": '{"case": 1}'}]}],
    )

    _ask(client)


def test_bedrock_adapter_forces_one_tool_shaped_like_the_schema(bedrock):
    client, stubber = bedrock
    tool_config = {
        "tools": [
            {
                "toolSpec": {
                    "name": "RiskAssessment",
                    "description": ANY,
                    "inputSchema": {"json": RiskAssessment.model_json_schema()},
                }
            }
        ],
        "toolChoice": {"tool": {"name": "RiskAssessment"}},
    }
    _expect(stubber, [_tool_use(ANSWER)], toolConfig=tool_config)

    _ask(client)


def test_bedrock_adapter_sends_max_tokens_and_omits_unset_temperature(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)], inferenceConfig={"maxTokens": 500})

    _ask(client, max_output_tokens=500)


def test_bedrock_adapter_sends_temperature_when_set(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)], inferenceConfig={"maxTokens": 1000, "temperature": 0.0})

    _ask(client, temperature=0.0)


# ---------- the answer ----------
def test_bedrock_adapter_returns_the_tool_input_as_the_schema(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)])

    assert _ask(client).output == RiskAssessment(**ANSWER)


def test_bedrock_adapter_finds_the_tool_use_after_text(bedrock):
    client, stubber = bedrock
    _expect(stubber, [{"text": "Here is my assessment."}, _tool_use(ANSWER)])

    assert _ask(client).output.risk_score == 22


def test_bedrock_adapter_returns_token_usage_the_api_reported(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)])

    usage = _ask(client).usage

    assert (usage.input_tokens, usage.output_tokens) == (900, 150)


def test_bedrock_adapter_reports_the_model_it_called(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use(ANSWER)])

    assert _ask(client).model == MODEL_ID


def test_bedrock_adapter_answer_without_tool_use_raises_invalid_llm_response(bedrock):
    client, stubber = bedrock
    _expect(stubber, [{"text": "I can't score this."}])

    with pytest.raises(InvalidLLMResponse, match="no RiskAssessment"):
        _ask(client)


def test_bedrock_adapter_tool_input_off_schema_raises_invalid_llm_response(bedrock):
    client, stubber = bedrock
    _expect(stubber, [_tool_use({"risk_score": "high"})])

    with pytest.raises(InvalidLLMResponse, match="RiskAssessment"):
        _ask(client)


# ---------- errors become domain errors ----------
def test_bedrock_adapter_api_error_raises_llm_error_naming_the_code(bedrock):
    client, stubber = bedrock
    stubber.add_client_error(
        "converse",
        service_error_code="AccessDeniedException",
        service_message="not authorized to perform bedrock:InvokeModel",
        http_status_code=403,
    )

    with pytest.raises(LLMError, match="AccessDeniedException"):
        _ask(client)


def test_bedrock_adapter_api_error_is_not_an_invalid_response(bedrock):
    client, stubber = bedrock
    stubber.add_client_error("converse", service_error_code="ThrottlingException")

    with pytest.raises(LLMError) as raised:
        _ask(client)

    assert not isinstance(raised.value, InvalidLLMResponse)


class _UnreachableBedrock:
    def converse(self, **request):
        raise EndpointConnectionError(
            endpoint_url="https://bedrock-runtime.us-east-1.amazonaws.com"
        )


def test_bedrock_adapter_unreachable_endpoint_raises_llm_error():
    with pytest.raises(LLMError, match="EndpointConnectionError"):
        _ask(_UnreachableBedrock())
