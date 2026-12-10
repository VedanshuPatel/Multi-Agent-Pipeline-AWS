# Risk scoring agent on Amazon Bedrock

This repo runs one agent from the Week 8 multi-agent underwriting pipeline, the **risk scoring agent**. Its model is OpenAI GPT-6 Luna on **Amazon Bedrock**, with **Amazon Nova Pro on Bedrock as the fallback**. Amazon Nova Lite is the forbidden model the deploy scripts use to prove the task role can't invoke anything else. Claude on Bedrock is blocked for our account, so we don't use it.

The agent reads a case (what the intake and enrichment agents produced), scores the applicant's risk of future claims from 0 to 100, and writes the result.

```
data/cases/APP-100x.json  ──►  risk_scoring_agent(intake, enrichment, llm)  ──►  {risk_score, risk_level,
  {case_id, intake,             │                                                 risk_factors, rationale,
   enrichment}                  └─ llm = FallbackLLM(                             model, fallback_error,
                                           BedrockAdapter(GPT-6 Luna),            usage, latency_ms}
                                           BedrockAdapter(Nova Pro fallback))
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
| `deploy/stack.yaml` | The whole AWS deployment as one CloudFormation stack: both IAM roles, the private network, the bucket, the ECR repository, the logs, the cluster and the task definition |
| `deploy/*.sh` | `deploy.sh`, `check-iam.sh`, `run.sh`, `teardown.sh`, and `env.sh`, which they share. See [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md) |
| `.env.example` | Template for your git-ignored `.env`: profile, region, both model IDs. No keys |
| `.github/workflows/ci.yml` | Runs `ruff` and `pytest` on every pull request and every push to `main` |

## Run locally

```bash
python3.15 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check .          # no test calls the network or AWS

aws bedrock list-inference-profiles --query "inferenceProfileSummaries[].inferenceProfileId"   # the model IDs
cp .env.example .env                  # then fill in the profile and the two model IDs
set -a && source .env && set +a       # load it into this shell
.venv/bin/python -m underwriting data/cases/APP-1003.json output/local/APP-1003.json
```

| Variable | Default | Meaning |
|---|---|---|
| `BEDROCK_MODEL_ID` | required | The primary Bedrock inference profile (or model) to call |
| `FALLBACK_MODEL_ID` | unset (no fallback) | Asked once when the primary fails |
| `MAX_OUTPUT_TOKENS` | `1000` (`4000` on Fargate) | Output token cap per call. Set `4000` when GPT-6 Luna is the primary: its reasoning tokens count as output. `deploy.sh` passes it to the Fargate task |
| `TEMPERATURE` | unset (the model's default) | 0–1 |
| `LLM_REQUEST_TIMEOUT_S` | `60` | Read timeout per Bedrock call. boto3 retries throttling and server errors (three attempts in all) before the fallback is asked |
| `AWS_DEFAULT_REGION` | your profile's region | boto3 reads this one, not `AWS_REGION` |

Besides the agent's own tests, `pytest` checks the deployment without calling AWS:
- [tests/test_stack.py](tests/test_stack.py) runs `cfn-lint` on the template and pins every IAM grant, network rule and task setting in it;
- [tests/test_deploy_scripts.py](tests/test_deploy_scripts.py) runs ShellCheck on the scripts, then runs them against a fake `aws` and `docker` and checks the commands they send.

## Deploy to AWS

```bash
./deploy/deploy.sh                # the stack, the image and the cases
./deploy/check-iam.sh             # least privilege, checked by the IAM policy simulator
./deploy/run.sh APP-1003          # one Fargate task in the private subnet; prints the log and the result
FORCE_FALLBACK=1 ./deploy/run.sh  # the primary is refused, so the Nova Pro fallback answers
./deploy/teardown.sh              # deletes everything
```

The deployment needs both model IDs in `.env`. [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md) is the step-by-step guide: prerequisites, the expected output of each step, the screenshots to take and troubleshooting.
