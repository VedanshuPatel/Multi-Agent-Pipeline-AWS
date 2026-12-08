# Risk scoring agent on Amazon Bedrock

This repo runs one agent from the Week 8 multi-agent underwriting pipeline, the **risk scoring agent**. Its model is Claude Sonnet on **Amazon Bedrock**, with an **OpenAI model on Bedrock as the fallback**.

The agent reads a case (what the intake and enrichment agents produced), scores the applicant's risk of future claims from 0 to 100, and writes the result.

```
data/cases/APP-100x.json  ──►  risk_scoring_agent(intake, enrichment, llm)  ──►  {risk_score, risk_level,
  {case_id, intake,             │                                                 risk_factors, rationale,
   enrichment}                  └─ llm = FallbackLLM(                             model, fallback_error,
                                           BedrockAdapter(Sonnet),                usage, latency_ms}
                                           BedrockAdapter(OpenAI fallback))
```

## Adapter pattern

The agent depends only on the `LLM` interface in [llm.py](src/underwriting/llm.py). [bedrock_adapter.py](src/underwriting/bedrock_adapter.py) is the only module that talks to Bedrock, and [bootstrap.py](src/underwriting/bootstrap.py) is the only place that picks it.

`FallbackLLM`, also in `llm.py`, is itself an `LLM`:
- it asks the primary model;
- if that fails with an `LLMError` (refused, throttled after boto3's retries, timed out, or a malformed answer), it asks the fallback once with the same request;
- the result's `fallback_error` records why.

Both models are on Bedrock, so the fallback needs no internet route and no API key.

The on-prem version of this repo swaps in an Ollama adapter there. [agents/risk_scoring.py](src/underwriting/agents/risk_scoring.py) is unchanged from Week 8.

## Layout

| Path | What |
|---|---|
| `src/underwriting/agents/risk_scoring.py` | The agent: one LLM call, then code checks the score and sets the level |
| `src/underwriting/bedrock_adapter.py` | Bedrock Converse with forced tool use for structured output; SDK errors become `LLMError` |
| `src/underwriting/storage.py` | Read and write JSON at `s3://bucket/key` or a local path |
| `src/underwriting/cli.py` | `python -m underwriting <input> <output>` |
| `data/cases/` | The three Week 8 test cases as the agent receives them. **APP-1003** is the shared test input |
| `Dockerfile` | `python:3.15-slim`, non-root; runs `python -m underwriting` |
| `.env.example` | Template for your git-ignored `.env`: profile, region, both model IDs. No keys |
| `.github/workflows/ci.yml` | Runs `ruff` and `pytest` on every pull request and every push to `main` |

## Run locally

```bash
python3.15 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check .          # no test calls the network

aws bedrock list-inference-profiles --query "inferenceProfileSummaries[].inferenceProfileId"   # the model IDs
cp .env.example .env                  # then fill in the profile and the two model IDs
set -a && source .env && set +a       # load it into this shell
.venv/bin/python -m underwriting data/cases/APP-1003.json output/local/APP-1003.json
```

| Variable | Default | Meaning |
|---|---|---|
| `BEDROCK_MODEL_ID` | required | The primary Bedrock inference profile (or model) to call |
| `FALLBACK_MODEL_ID` | unset (no fallback) | Asked once when the primary fails |
| `MAX_OUTPUT_TOKENS` | `1000` | Output token cap per call |
| `TEMPERATURE` | unset (the model's default) | 0–1 |
| `LLM_REQUEST_TIMEOUT_S` | `60` | Read timeout per Bedrock call. boto3 retries throttling and server errors (three attempts in all) before the fallback is asked |
| `AWS_DEFAULT_REGION` | your profile's region | boto3 reads this one, not `AWS_REGION` |
