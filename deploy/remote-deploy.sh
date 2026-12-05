#!/usr/bin/env bash
# Runs on the instance via SSM Run Command (see .github/workflows/deploy.yml).
#   remote-deploy.sh <s3-bucket> <git-sha>
set -euo pipefail
BUCKET="$1"
SHA="$2"
ROOT=/opt/healthsync
REL="$ROOT/releases/$SHA"

mkdir -p "$REL"
aws s3 cp "s3://$BUCKET/deploy/healthsync-$SHA.tgz" /tmp/healthsync.tgz
tar -xzf /tmp/healthsync.tgz -C "$REL"
rm -f /tmp/healthsync.tgz
ln -sfn "$REL" "$ROOT/current"

bash "$ROOT/current/deploy/fetch-env.sh" "$ROOT/current/.env"
set -a; . "$ROOT/current/.env"; set +a

cd "$ROOT/current/deploy"
docker compose --profile prod up -d --build --remove-orphans
docker compose --profile prod run --rm web healthsync init-db

install -m 644 "$ROOT/current/deploy/systemd/"*.service "$ROOT/current/deploy/systemd/"*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now healthsync-sync.timer healthsync-backup.timer

# Keep the five newest releases.
ls -1dt "$ROOT"/releases/* | tail -n +6 | xargs -r rm -rf
docker image prune -f >/dev/null
echo "Deployed $SHA"
