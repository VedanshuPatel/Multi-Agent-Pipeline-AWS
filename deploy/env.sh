# shellcheck shell=bash
# Shared settings for the deploy scripts: each one sources this file, which makes no AWS call.
#
# Settings come from the repo's .env (cp .env.example .env), or from your shell; ENV_FILE points
# elsewhere. AWS credentials come from your admin profile (AWS_PROFILE): the agent never uses them.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$DEPLOY_DIR")"
ENV_FILE="${ENV_FILE:-${REPO_DIR}/.env}"
if [[ -f "$ENV_FILE" ]]; then
  set -a  # export every variable the file sets
  # shellcheck source=/dev/null
  source "$ENV_FILE"
  set +a
fi

export AWS_PAGER=""  # print results instead of opening a pager
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"
# shellcheck disable=SC2034  # used by the scripts that source this file
REGION="$AWS_DEFAULT_REGION"
# The cohort's naming convention: the stack, and every name in it, start with this prefix.
# Hyphens only, since stack and bucket names allow no underscores.
STACK="${NAME_PREFIX:-cohort2-team-vedanshu-underwriting}"
# shellcheck disable=SC2034
CONTAINER="$STACK"

step() { printf '\n==> %s\n' "$*"; }

# output NAME: one of the stack's outputs, e.g. BucketName.
output() {
  aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

# The task role may invoke exactly these two models, so the stack needs both.
require_model_ids() {
  : "${BEDROCK_MODEL_ID:?Set BEDROCK_MODEL_ID in .env to the GPT-6 Luna inference profile ID (docs/DEPLOY_AWS.md, step 2)}"
  : "${FALLBACK_MODEL_ID:?Set FALLBACK_MODEL_ID in .env to the Nova Pro inference profile ID (docs/DEPLOY_AWS.md, step 2)}"
}

# foundation_model PROFILE: the model behind a cross-region inference profile, e.g.
# amazon.nova-pro-v1:0 for us.amazon.nova-pro-v1:0
foundation_model() {
  local arn
  arn="$(aws bedrock get-inference-profile --inference-profile-identifier "$1" \
    --query 'models[0].modelArn' --output text)"
  echo "${arn##*/}"
}
