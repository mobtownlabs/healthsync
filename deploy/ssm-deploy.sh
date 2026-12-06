#!/usr/bin/env bash
# Run by the Deploy workflow: tell the instance to fetch a release tarball from S3 and run
# remote-deploy.sh, then wait for it and print its output. Fails if the deploy fails.
# Usage: ssm-deploy.sh <instance-id> <bucket> <sha>   (AWS_REGION must be set)
set -euo pipefail
INSTANCE="$1" BUCKET="$2" SHA="$3"
: "${AWS_REGION:?set AWS_REGION}"

remote="aws s3 cp s3://${BUCKET}/deploy/healthsync-${SHA}.tgz /tmp/hs.tgz \
&& rm -rf /tmp/hs && mkdir -p /tmp/hs && tar -xzf /tmp/hs.tgz -C /tmp/hs deploy/remote-deploy.sh \
&& AWS_REGION=${AWS_REGION} bash /tmp/hs/deploy/remote-deploy.sh ${BUCKET} ${SHA}"
params="$(mktemp)"
jq -n --arg c "$remote" '{commands: [$c]}' > "$params"

CMD_ID=$(aws ssm send-command --instance-ids "$INSTANCE" --document-name AWS-RunShellScript \
  --comment "healthsync ${SHA}" --parameters "file://${params}" --query Command.CommandId --output text)
echo "SSM command $CMD_ID"

STATUS=Pending
for _ in $(seq 1 60); do
  STATUS=$(aws ssm get-command-invocation --command-id "$CMD_ID" --instance-id "$INSTANCE" --query Status --output text 2>/dev/null || echo Pending)
  case "$STATUS" in
    Success|Failed|Cancelled|TimedOut) break ;;
  esac
  sleep 10
done
aws ssm get-command-invocation --command-id "$CMD_ID" --instance-id "$INSTANCE" \
  --query '[Status,StandardOutputContent,StandardErrorContent]' --output text | tail -60
test "$STATUS" = "Success"
