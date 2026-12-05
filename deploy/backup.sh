#!/usr/bin/env bash
# Nightly: pg_dump from the db container, gzip, upload to S3 with KMS encryption.
set -euo pipefail
cd /opt/healthsync/current/deploy
set -a; . ../.env; set +a
KEY="backups/healthsync-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
docker compose exec -T db pg_dump -U healthsync --no-owner healthsync | gzip |
  aws s3 cp - "s3://${HEALTHSYNC_S3_BUCKET}/${KEY}" --sse aws:kms --region "${HEALTHSYNC_AWS_REGION}"
echo "Uploaded ${KEY}"
