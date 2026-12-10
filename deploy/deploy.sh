#!/usr/bin/env bash
# Create or update the whole stack, then build and push the agent's image and upload the cases.
#
#   ./deploy/deploy.sh
#
# Safe to re-run: CloudFormation changes only what differs, and each image is tagged with the
# git commit it was built from.
# shellcheck source=deploy/env.sh
source "$(dirname "$0")/env.sh"
require_model_ids

TAG="$(git -C "$REPO_DIR" rev-parse --short HEAD)"
[[ -z "$(git -C "$REPO_DIR" status --porcelain)" ]] || TAG="${TAG}-dirty"

step "Look up what the stack needs"
ZONE="$(aws ec2 describe-vpc-endpoint-services \
  --service-names "com.amazonaws.${REGION}.bedrock-runtime" \
  --query 'ServiceDetails[0].AvailabilityZones[0]' --output text)"
S3_PREFIX_LIST="$(aws ec2 describe-managed-prefix-lists \
  --filters "Name=prefix-list-name,Values=com.amazonaws.${REGION}.s3" \
  --query 'PrefixLists[0].PrefixListId' --output text)"
MODEL="$(foundation_model "$BEDROCK_MODEL_ID")"
FALLBACK_MODEL="$(foundation_model "$FALLBACK_MODEL_ID")"
echo "zone with a bedrock-runtime endpoint: ${ZONE}"
echo "S3 prefix list:                       ${S3_PREFIX_LIST}"
echo "primary:  ${BEDROCK_MODEL_ID} -> ${MODEL}"
echo "fallback: ${FALLBACK_MODEL_ID} -> ${FALLBACK_MODEL}"

step "Deploy the stack ${STACK} (about 5 minutes the first time)"
aws cloudformation deploy --stack-name "$STACK" --template-file "${DEPLOY_DIR}/stack.yaml" \
  --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
  --tags Cohort=cohort2 Team=team_vedanshu Project=underwriting \
  --parameter-overrides \
  "BedrockModelId=${BEDROCK_MODEL_ID}" "BedrockFoundationModel=${MODEL}" \
  "FallbackModelId=${FALLBACK_MODEL_ID}" "FallbackFoundationModel=${FALLBACK_MODEL}" \
  "ImageTag=${TAG}" "AvailabilityZone=${ZONE}" "S3PrefixListId=${S3_PREFIX_LIST}" \
  "NamePrefix=${STACK}" "MaxOutputTokens=${MAX_OUTPUT_TOKENS:-4000}"
aws cloudformation describe-stack-resources --stack-name "$STACK" --output table \
  --query 'StackResources[].{Resource:LogicalResourceId,Type:ResourceType,Status:ResourceStatus}'

REPOSITORY="$(output RepositoryUri)"
IMAGE="${REPOSITORY}:${TAG}"
step "Build ${IMAGE} for linux/amd64"
docker build --platform linux/amd64 --tag "$IMAGE" "$REPO_DIR"

step "Push it to ECR"
aws ecr get-login-password | docker login --username AWS --password-stdin "${REPOSITORY%%/*}"
docker push "$IMAGE"

BUCKET="$(output BucketName)"
step "Upload the cases to s3://${BUCKET}/input/"
aws s3 cp "${REPO_DIR}/data/cases/" "s3://${BUCKET}/input/" --recursive \
  --exclude "*" --include "*.json"
