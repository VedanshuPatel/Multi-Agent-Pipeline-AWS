#!/usr/bin/env bash
# Score one case on ECS Fargate, in the private subnet, with no public IP.
#
#   ./deploy/run.sh                      scores APP-1003, the shared test input
#   ./deploy/run.sh APP-1001             scores another case from data/cases/
#   FORCE_FALLBACK=1 ./deploy/run.sh     points the primary at a model the task role may not
#                                        invoke: Bedrock refuses it, and the fallback answers
#
# Waits for the task to stop, then prints its status, the agent's log and the result it wrote
# to S3. Exits with the task's exit code.
# shellcheck source=deploy/env.sh
source "$(dirname "$0")/env.sh"

CASE_ID="${1:-APP-1003}"
BUCKET="$(output BucketName)"
CLUSTER="$(output ClusterName)"
TASK_DEFINITION="$(output TaskDefinitionArn)"
SUBNET="$(output SubnetId)"
SECURITY_GROUP="$(output TaskSecurityGroupId)"
LOG_GROUP="$(output LogGroupName)"
INPUT="s3://${BUCKET}/input/${CASE_ID}.json"
OUTPUT="s3://${BUCKET}/output/${CASE_ID}.json"
ENVIRONMENT=""
if [[ "${FORCE_FALLBACK:-}" == "1" ]]; then
  DENIED_MODEL_ID="us.amazon.nova-lite-v1:0"  # not in the task role's policy
  forbidden_but_used() {
    echo "run.sh: the forbidden model ${DENIED_MODEL_ID} is $1, so the task role may invoke" \
      "it and FORCE_FALLBACK would prove nothing. Change DENIED_MODEL_ID." >&2
    exit 1
  }
  [[ "$DENIED_MODEL_ID" != "${BEDROCK_MODEL_ID:-}" ]] || forbidden_but_used BEDROCK_MODEL_ID
  [[ "$DENIED_MODEL_ID" != "${FALLBACK_MODEL_ID:-}" ]] || forbidden_but_used FALLBACK_MODEL_ID
  OUTPUT="s3://${BUCKET}/output/${CASE_ID}-fallback.json"
  ENVIRONMENT=",\"environment\":[{\"name\":\"BEDROCK_MODEL_ID\",\"value\":\"${DENIED_MODEL_ID}\"}]"
fi

step "Run ${CASE_ID} on Fargate: private subnet, task security group, no public IP"
TASK="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$TASK_DEFINITION" \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[${SUBNET}],securityGroups=[${SECURITY_GROUP}],assignPublicIp=DISABLED}" \
  --overrides "{\"containerOverrides\":[{\"name\":\"${CONTAINER}\",\"command\":[\"${INPUT}\",\"${OUTPUT}\"]${ENVIRONMENT}}]}" \
  --query 'tasks[0].taskArn' --output text)"
echo "$TASK"
echo "command: ${INPUT} ${OUTPUT}"
[[ -z "$ENVIRONMENT" ]] || echo "primary model overridden to ${DENIED_MODEL_ID}: expect fallback_error"

step "Waiting for the task to stop (about a minute)"
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK"
aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" --output table --query 'tasks[0].{
  Status:lastStatus, StopCode:stopCode, StoppedReason:stoppedReason,
  ExitCode:containers[0].exitCode, Network:attachments[0].details}'
EXIT_CODE="$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" \
  --query 'tasks[0].containers[0].exitCode' --output text)"

step "The agent's log in CloudWatch (${LOG_GROUP})"
aws logs get-log-events --log-group-name "$LOG_GROUP" \
  --log-stream-name "agent/${CONTAINER}/${TASK##*/}" --query 'events[].message' --output text

if [[ "$EXIT_CODE" == "0" ]]; then
  step "The result in ${OUTPUT}"
  aws s3 cp "$OUTPUT" -
fi
exit "${EXIT_CODE/None/1}"
