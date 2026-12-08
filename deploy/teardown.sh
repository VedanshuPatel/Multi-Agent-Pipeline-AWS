#!/usr/bin/env bash
# Delete everything: empty the bucket, which CloudFormation won't delete while it holds objects,
# then delete the stack, which removes every other resource, the images included.
#
# Run it right after the screenshots: the four interface endpoints are billed by the hour.
# shellcheck source=deploy/env.sh
source "$(dirname "$0")/env.sh"

BUCKET="$(output BucketName)"
if [[ -n "$BUCKET" && "$BUCKET" != "None" ]]; then
  step "Empty s3://${BUCKET}"
  aws s3 rm "s3://${BUCKET}" --recursive
fi

step "Delete the stack ${STACK} (about 5 minutes)"
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK"
aws cloudformation list-stacks --stack-status-filter DELETE_COMPLETE --output table \
  --query "StackSummaries[?StackName=='${STACK}'] | [0].{Stack:StackName,Status:StackStatus,Deleted:DeletionTime}"
