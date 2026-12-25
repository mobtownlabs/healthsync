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

# Back up the database with the running release before anything changes. If the backup fails, the
# deploy stops here and the running release stays as it is. A first deploy has nothing to back up.
if [ -e "$ROOT/current/.env" ]; then
  echo "Backing up the database before the deploy"
  bash "$ROOT/current/deploy/backup.sh"
fi

ln -sfn "$REL" "$ROOT/current"

bash "$ROOT/current/deploy/fetch-env.sh" "$ROOT/current/.env"
set -a; . "$ROOT/current/.env"; set +a

cd "$ROOT/current/deploy"
docker compose --profile prod up -d --build --remove-orphans
docker compose --profile prod run --rm web healthsync migrate
docker compose --profile prod run --rm web healthsync migrate-tokens || echo "migrate-tokens skipped (no admin account yet)"

install -m 644 "$ROOT/current/deploy/systemd/"*.service "$ROOT/current/deploy/systemd/"*.timer /etc/systemd/system/

# Sync schedule in the owner's time zone, from the SYNC_TIMES (e.g. 08:00,20:00) and TIMEZONE settings.
SCHEDULE_DIR=/etc/systemd/system/healthsync-sync.timer.d
mkdir -p "$SCHEDULE_DIR"
LINES=""
TIMES="${HEALTHSYNC_SYNC_TIMES:-08:00,20:00}"
for t in ${TIMES//,/ }; do
  spec="*-*-* ${t}:00 ${HEALTHSYNC_TIMEZONE:-UTC}"
  if systemd-analyze calendar "$spec" >/dev/null 2>&1; then
    LINES="${LINES}OnCalendar=${spec}"$'\n'
  else
    echo "Skipping invalid sync time: $spec"
  fi
done
if [ -n "$LINES" ]; then
  printf '[Timer]\nOnCalendar=\n%s' "$LINES" > "$SCHEDULE_DIR/schedule.conf"
else
  rm -f "$SCHEDULE_DIR/schedule.conf"
fi
systemctl daemon-reload
systemctl enable --now healthsync-sync.timer healthsync-backup.timer healthsync-libre.timer
systemctl restart healthsync-sync.timer healthsync-libre.timer
systemctl list-timers healthsync-sync.timer --no-pager | head -3

# Keep the five newest releases.
ls -1dt "$ROOT"/releases/* | tail -n +6 | xargs -r rm -rf
docker image prune -f >/dev/null
echo "Deployed $SHA"
