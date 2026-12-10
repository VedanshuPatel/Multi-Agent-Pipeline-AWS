# Deploying the risk scoring agent to AWS

This guide takes the agent from your laptop to an ECS Fargate task that:
- runs under its own least-privilege IAM role;
- sits in a private subnet with no route to the internet;
- calls OpenAI GPT-6 Luna on Amazon Bedrock, and Amazon Nova Pro on Bedrock if Luna fails.

All of it is one CloudFormation stack, [deploy/stack.yaml](../deploy/stack.yaml), so one command creates it and one deletes it. Follow the steps in order: each one says what to screenshot for the lab PDF. Plan on about 30 minutes, most of it the first deploy and the image build.

```
 laptop (admin profile)                  AWS account, one region
 ──────────────────────                  ─────────────────────────────────────────────────────────
 deploy/deploy.sh ── cloudformation ───► stack cohort2-team-vedanshu-underwriting:
                                           IAM: task role + execution role
                                           VPC 10.0.0.0/16
                                            └─ private subnet 10.0.1.0/24 (no IGW, no NAT)
                                                ├─ ECS Fargate task ── HTTPS ─┐  (task SG)
                                                └─ VPC endpoints ◄────────────┘  (endpoint SG)
                                                   ecr.api · ecr.dkr · logs · bedrock-runtime · s3
                                           S3 bucket · ECR repository · log group · ECS cluster
                  ── docker push ──────► the image, tagged with the git commit
                  ── s3 cp ────────────► the three cases, under input/
 deploy/check-iam.sh ── simulator ─────► what the task role may and may not do
 deploy/run.sh ── ecs run-task ────────► the task reads input/, calls Bedrock, writes output/
 deploy/teardown.sh ── delete-stack ───► deletes all of the above
```

Every permission and network rule in the stack is pinned by a test in [tests/test_stack.py](../tests/test_stack.py), and the scripts by [tests/test_deploy_scripts.py](../tests/test_deploy_scripts.py). `pytest` runs both, with no AWS call.

## Naming

Everything the stack creates starts with the cohort prefix `cohort2-team-vedanshu-underwriting`. That covers the stack, both IAM roles and their policies, the bucket (`…-<account>-<region>`), the ECR repository, the cluster, the task family and its container, the log group (`/ecs/…`, with one `agent/<container>/<task>` stream per run) and the network's Name tags. `deploy.sh` also tags the stack with `Cohort=cohort2`, `Team=team_vedanshu` and `Project=underwriting`, and CloudFormation copies those tags to every resource that supports them.

**Why:** the cohort shares one AWS account. The prefix keeps our resources apart from other teams' and lets IAM permissions be scoped to our own resources by name. The prefix uses hyphens only, because stack and bucket names don't allow underscores. To deploy under another prefix, set `NAME_PREFIX` in `.env` (at most 40 characters: lowercase letters, digits and hyphens).

## 1. Prerequisites

| What | How | Check |
|---|---|---|
| Python 3.15 | `brew install python@3.15` | `python3.15 --version` |
| AWS CLI v2 | `brew install awscli` | `aws --version` |
| Docker Desktop, running | `brew install --cask docker`, then open Docker.app once | `docker info` |
| Admin credentials: an IAM Identity Center profile, **never the root user** | `aws configure sso` | `aws sts get-caller-identity` prints your account |
| Your `.env` | `cp .env.example .env`, then set `AWS_PROFILE` to that profile and `AWS_DEFAULT_REGION` (default `us-east-1`). Step 2 fills in the model IDs | Every deploy script loads it. For laptop runs, load it with `set -a && source .env && set +a` |
| Bedrock model access enabled for OpenAI GPT-6 Luna and Amazon Nova Pro in `us-east-1` | Bedrock console (`us-east-1`) → **Model catalog** → each model | Step 3 succeeds for both |

Or use AWS CloudShell, which already has the AWS CLI and Docker.

Your admin credentials are used only to *create* the stack. The agent never sees them: on ECS it runs under the task role. Keep access keys out of `.env`: the profile is enough.

## 2. Pick the models: two inference profile IDs

New models on Bedrock are called through an **inference profile**. A `us.` profile keeps processing inside US regions. You need two:
- **Primary:** OpenAI GPT-6 Luna, `us.openai.gpt-6-luna`.
  Why Luna first: it costs about half as much per call as Nova Pro (about $0.0012 against about $0.0025 for one case).
- **Fallback:** Amazon Nova Pro, `us.amazon.nova-pro-v1:0`. It is asked once when Luna fails: refused, throttled after boto3's retries, timed out, or a malformed answer.

A third model, Amazon Nova Lite (`us.amazon.nova-lite-v1:0`), is the **forbidden** model: the task role may not invoke it, and steps 5 and 7 use it to prove that. Claude on Bedrock is blocked for our account (a channel program account), so we don't use it.

```bash
aws bedrock list-inference-profiles \
  --query "inferenceProfileSummaries[?contains(inferenceProfileId, 'nova-pro') || contains(inferenceProfileId, 'openai')].[inferenceProfileId, status]" \
  --output table
```

Check that both are `ACTIVE`, then put them into `.env`:

```bash
BEDROCK_MODEL_ID=us.openai.gpt-6-luna
FALLBACK_MODEL_ID=us.amazon.nova-pro-v1:0
MAX_OUTPUT_TOKENS=4000
```

**Why `MAX_OUTPUT_TOKENS=4000`:** Luna is a reasoning model, and its reasoning tokens count as output. At the default of 1000 it can spend the whole budget before it answers, and the call fails with `stop reason max_tokens`. This setting applies to laptop runs only: the Fargate task doesn't receive `MAX_OUTPUT_TOKENS` (see [Troubleshooting](#troubleshooting)).

**Why the fallback is Nova Pro, on Bedrock:**
- **A different provider.** An OpenAI outage, quota limit or model retirement doesn't take the fallback down with it.
- **Still on Bedrock.** The private subnet has no internet route. A model on Bedrock is reached through the same `bedrock-runtime` endpoint, under the same task role, with no API key. A fallback outside AWS would need a NAT gateway and a secret, which this design avoids.

**Constraints on the fallback:**
- It must be a `us.` inference profile: `deploy.sh` looks up the model behind it with `get-inference-profile`.
- It must support tool use through the Converse API. Step 3 checks this.
- A fallback answers only when Luna fails, so it doesn't need to be the largest model; compare prices on the Bedrock pricing page if you switch it.

The task role may invoke these two models and no other.

## 3. Smoke test on your laptop

This checks the code, both model IDs and your Bedrock access before anything is deployed:

```bash
python3.15 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest                     # all green, no network
set -a && source .env && set +a      # load your settings into this shell

# 1. GPT-6 Luna, with the fallback configured
.venv/bin/python -m underwriting data/cases/APP-1003.json output/local/APP-1003.json

# 2. The fallback model on its own: it must handle the same request
BEDROCK_MODEL_ID="$FALLBACK_MODEL_ID" FALLBACK_MODEL_ID= \
  .venv/bin/python -m underwriting data/cases/APP-1003.json output/local/APP-1003-nova-pro.json
```

**Expected,** for each run:
- one JSON line with `"case_id": "APP-1003"` and a `risk` block (`risk_score`, `risk_level`, `risk_factors`, `rationale`);
- the model ID that answered, `"fallback_error": null`, `"prompt_version": "risk-scoring-v3"` and token counts;
- exit code 0.

If the second run fails, see the fallback rows in [Troubleshooting](#troubleshooting) before you deploy.

## 4. Deploy: the stack, the image and the cases

```bash
./deploy/deploy.sh
```

It:
1. **Looks up** the four values the stack needs: a zone that offers the `bedrock-runtime` endpoint, the S3 prefix list for the security group, and the foundation model behind each profile.
2. **Deploys the stack** with `aws cloudformation deploy`. The first time takes about 5 minutes, most of it the VPC endpoints. A re-run changes only what differs.
3. **Builds** the image for `linux/amd64`, tagged with the git commit, and **pushes** it to the stack's ECR repository.
4. **Uploads** the three cases to `s3://cohort2-team-vedanshu-underwriting-<account>-<region>/input/`.

The task runs on X86_64 so the image can be built in AWS CloudShell. ARM64 (Graviton) is about 20% cheaper on Fargate; to switch back, change stack.yaml and deploy.sh together.

**Expected:**
- `Successfully created/updated stack - cohort2-team-vedanshu-underwriting`, then a table of every resource in `CREATE_COMPLETE`;
- the build and push output;
- three `upload:` lines.

📸 **Screenshot 2:**
- the terminal, from the stack deploy through the push;
- CloudFormation console → **Stacks** → `cohort2-team-vedanshu-underwriting` → **Resources**: everything the stack created.

## 5. Check least privilege

```bash
./deploy/check-iam.sh
```

It asks the IAM policy simulator, which is AWS's own policy evaluation, 15 questions about the deployed task role:
- **6 it must allow:** read `input/`, write `output/`, and invoke each model through its profile;
- **9 it must deny:** for example writing `input/`, reading `output/`, deleting, listing, calling a model directly, calling another model, reading secrets, passing a role.

**Expected:** every line starts with `ok`, and the script exits with 0.

```
==> What the task role cohort2-team-vedanshu-underwriting-task-role may do
  ok          s3:GetObject                   allowed       arn:aws:s3:::…/input/APP-1003.json
  ok          bedrock:InvokeModel            allowed       arn:aws:bedrock:…:inference-profile/us.openai.gpt-6-luna
  …
  ok          bedrock:InvokeModel            allowed       arn:aws:bedrock:…:inference-profile/us.amazon.nova-pro-v1:0
  ok          bedrock:InvokeModel            allowed       arn:aws:bedrock:…::foundation-model/amazon.nova-pro-v1:0 (through its profile)
==> What it may not do
  ok          s3:DeleteObject                implicitDeny  arn:aws:s3:::…/input/APP-1003.json
  …
  ok          bedrock:InvokeModel            implicitDeny  arn:aws:bedrock:…::foundation-model/amazon.nova-pro-v1:0
  ok          bedrock:InvokeModel            implicitDeny  arn:aws:bedrock:…::foundation-model/amazon.nova-lite-v1:0
  …
```

📸 **Screenshot 1:**
- IAM console → **Roles** → `cohort2-team-vedanshu-underwriting-task-role`: the **Permissions** tab with the policy expanded to JSON, and the **Trust relationships** tab;
- the same for `cohort2-team-vedanshu-underwriting-execution-role`;
- the terminal's simulator output.

## 6. Look at the network

Nothing to run: the stack built it in step 4.

📸 **Screenshot 4**, VPC console:
- **Route tables** → `cohort2-team-vedanshu-underwriting-private-rt` → **Routes**: only `local`, plus the S3 prefix list through the gateway endpoint. No internet or NAT gateway;
- **Security groups** → `cohort2-team-vedanshu-underwriting-task-sg` and `cohort2-team-vedanshu-underwriting-endpoints-sg` → **Inbound rules** and **Outbound rules**;
- **Endpoints**, filtered on the VPC: `ecr.api`, `ecr.dkr`, `logs`, `bedrock-runtime` (interface) and `s3` (gateway).

## 7. Run the agent on Fargate

```bash
./deploy/run.sh               # APP-1003, the test input shared with the on-prem deployment
./deploy/run.sh APP-1001      # and the other two, for the comparison
./deploy/run.sh APP-1002
```

Each run starts the task in the private subnet with `assignPublicIp=DISABLED`, and waits for it to stop. It then prints:
- the task's status and **exit code**;
- its network attachment: a private IP in `10.0.1.0/24`, and no public IP;
- the agent's log line from CloudWatch;
- the result it wrote to `s3://…/output/<case>.json`.

**Expected:**
- `ExitCode: 0` and the result JSON, with GPT-6 Luna (`us.openai.gpt-6-luna`) as `model` and `"fallback_error": null`;
  if `model` is Nova Pro and `fallback_error` mentions `max_tokens`, Luna ran out of output budget: see the `max_tokens` row in [Troubleshooting](#troubleshooting);
- APP-1001 scores low, APP-1002 (recent DUI) high, and APP-1003 high or upper-medium.

📸 **Screenshot 3:**
- the terminal for `./deploy/run.sh`;
- optionally, CloudWatch console → **Log groups** → `/ecs/cohort2-team-vedanshu-underwriting` → the task's stream.

### The fallback, on Fargate

```bash
FORCE_FALLBACK=1 ./deploy/run.sh
```

This run points the primary at a model the task role may not invoke, Nova Lite (`us.amazon.nova-lite-v1:0`). `run.sh` refuses to start if Nova Lite is your `BEDROCK_MODEL_ID` or `FALLBACK_MODEL_ID`, since the test would then prove nothing:
1. Bedrock refuses the call with `AccessDeniedException`.
2. The agent asks the Nova Pro fallback, which answers.

The result goes to `output/APP-1003-fallback.json`, so the normal result isn't overwritten. This one run shows both the fallback and least privilege at work.

**Expected:**
- `ExitCode: 0`;
- `model` is your `FALLBACK_MODEL_ID`;
- `fallback_error` starts with `LLMError: ClientError: An error occurred (AccessDeniedException)`.

📸 **Screenshot 3b:** the terminal for this run.

## 8. Tear down (right after the screenshots)

```bash
./deploy/teardown.sh
```

It empties the bucket, which CloudFormation won't delete while it holds objects. It then deletes the stack, which removes every other resource, the images included, and waits until the deletion is complete.

**Expected:** a final table with `DELETE_COMPLETE`. The four interface endpoints are billed by the hour while they exist, so don't skip this step. To double-check, look at VPC console → **Endpoints**: none should be left.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `AccessDeniedException` calling Bedrock in step 3 | The model isn't enabled for the account, or the use-case form is missing | Bedrock console → Model catalog → the model; submit the form, then retry |
| `ValidationException … on-demand throughput isn't supported` | `BEDROCK_MODEL_ID` is a bare model ID | Use the `us.` inference profile ID from step 2 |
| `Missing environment variables: BEDROCK_MODEL_ID` | `.env` isn't loaded in this shell | `set -a && source .env && set +a` |
| A script stops with `FALLBACK_MODEL_ID: Set FALLBACK_MODEL_ID…` | The deployment needs both models | Fill in `FALLBACK_MODEL_ID` in `.env` (step 2) |
| `deploy.sh` fails at `get-inference-profile` | One of the two IDs is a bare model ID, not a profile | Use the `us.` profile IDs from step 2 |
| `ExpiredToken`, or `Error when retrieving token from sso` | Your SSO session ended | `aws sso login`, then re-run the script |
| `Cannot connect to the Docker daemon` | Docker Desktop isn't running | Open Docker.app, wait for it to start, re-run `deploy.sh` |
| `deploy.sh` fails with `Failed to create/update the stack` | A resource couldn't be created | CloudFormation console → the stack → **Events**: the first `CREATE_FAILED` row says why |
| `… is in ROLLBACK_COMPLETE state and can not be updated` | The stack's first create failed, and CloudFormation rolled it back | Fix the cause from **Events**, run `./deploy/teardown.sh`, then `./deploy/deploy.sh` |
| `CREATE_FAILED` on `Bucket`: `already exists` | A bucket named `cohort2-team-vedanshu-underwriting-<account>-<region>` is left from an earlier attempt | Empty and delete it in the S3 console, then deploy again |
| The fallback-only smoke test fails with `ValidationException` mentioning `toolChoice` or tools | That model doesn't accept forced tool use through Converse | Pick another profile from step 2 that supports tool use through Converse |
| `InvalidLLMResponse: response carried no RiskAssessment (stop reason max_tokens)`, or on Fargate Nova Pro answering with that as `fallback_error` | A reasoning model such as GPT-6 Luna spent its output budget before answering | Set `MAX_OUTPUT_TOKENS=4000` in `.env` for laptop runs. For Fargate, also add it to the container's `Environment` in `deploy/stack.yaml` and to the expected environment in `tests/test_stack.py`, then re-run `deploy.sh` |
| `error … primary failed (…); fallback failed (…)` | Both models failed. The two reasons are in the message | Fix the first one; the fallback covers only one model at a time |
| Task stops with `CannotPullContainerError` | The task can't reach ECR: an endpoint or a security group rule is missing | Check that `ecr.api`, `ecr.dkr` and the **s3 gateway** endpoint exist (image layers come from S3) and that the task SG allows HTTPS to the endpoints SG |
| Task stops with `ResourceInitializationError … logs` | The `logs` endpoint is missing, or the execution role can't write the log group | Check the stack's **Resources** and the execution role's policy |
| `exec format error` in the logs | The image was built for the wrong CPU | `deploy.sh` builds `linux/amd64`, matching the task definition; don't change one without the other |
| Exit code 1, with `error … AccessDenied` in the logs | The task role lacks a permission (e.g. a different bucket or model) | `./deploy/check-iam.sh`; compare with `TaskRole` in `deploy/stack.yaml` |
| `teardown.sh` ends in `DELETE_FAILED` | Something was written to the bucket after it was emptied | Run `./deploy/teardown.sh` again |
