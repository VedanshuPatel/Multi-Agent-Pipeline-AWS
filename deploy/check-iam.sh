#!/usr/bin/env bash
# Least privilege, checked by AWS itself: asks the IAM policy simulator what the deployed task
# role may and may not do. Prints one line per check; exits with 1 if any answer is unexpected.
# shellcheck source=deploy/env.sh
source "$(dirname "$0")/env.sh"
require_model_ids

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
ROLE="$(output TaskRoleArn)"
BUCKET="$(output BucketName)"
PROFILES="arn:aws:bedrock:${REGION}:${ACCOUNT}:inference-profile"
MODELS="arn:aws:bedrock:${REGION}::foundation-model"
PROFILE="${PROFILES}/${BEDROCK_MODEL_ID}"
MODEL="${MODELS}/$(foundation_model "$BEDROCK_MODEL_ID")"
FALLBACK_PROFILE="${PROFILES}/${FALLBACK_MODEL_ID}"
FALLBACK_MODEL="${MODELS}/$(foundation_model "$FALLBACK_MODEL_ID")"
unexpected=0

# expect DECISION ACTION RESOURCE [PROFILE]: simulate one request, made through PROFILE if given.
expect() {
  local want="$1" action="$2" resource="$3" through="${4:-}" context="" got mark="ok"
  [[ -z "$through" ]] ||
    context="ContextKeyName=bedrock:InferenceProfileArn,ContextKeyValues=${through},ContextKeyType=string"
  got="$(aws iam simulate-principal-policy --policy-source-arn "$ROLE" \
    --action-names "$action" --resource-arns "$resource" \
    ${context:+--context-entries "$context"} \
    --query 'EvaluationResults[0].EvalDecision' --output text)"
  if [[ "$got" != "$want" ]]; then
    mark="UNEXPECTED"
    unexpected=1
  fi
  printf '  %-11s %-30s %-13s %s%s\n' "$mark" "$action" "$got" "$resource" "${through:+ (through its profile)}"
}

step "What the task role ${ROLE##*/} may do"
expect allowed s3:GetObject "arn:aws:s3:::${BUCKET}/input/APP-1003.json"
expect allowed s3:PutObject "arn:aws:s3:::${BUCKET}/output/APP-1003.json"
expect allowed bedrock:InvokeModel "$PROFILE"
expect allowed bedrock:InvokeModel "$MODEL" "$PROFILE"
expect allowed bedrock:InvokeModel "$FALLBACK_PROFILE"
expect allowed bedrock:InvokeModel "$FALLBACK_MODEL" "$FALLBACK_PROFILE"

step "What it may not do"
expect implicitDeny s3:PutObject "arn:aws:s3:::${BUCKET}/input/APP-1003.json"
expect implicitDeny s3:GetObject "arn:aws:s3:::${BUCKET}/output/APP-1003.json"
expect implicitDeny s3:DeleteObject "arn:aws:s3:::${BUCKET}/input/APP-1003.json"
expect implicitDeny s3:ListBucket "arn:aws:s3:::${BUCKET}"
expect implicitDeny bedrock:InvokeModel "$MODEL"
expect implicitDeny bedrock:InvokeModel "$FALLBACK_MODEL"
expect implicitDeny bedrock:InvokeModel "${MODELS}/amazon.nova-lite-v1:0"
expect implicitDeny secretsmanager:GetSecretValue "arn:aws:secretsmanager:${REGION}:${ACCOUNT}:secret:any"
expect implicitDeny iam:PassRole "arn:aws:iam::${ACCOUNT}:role/any"
exit "$unexpected"
