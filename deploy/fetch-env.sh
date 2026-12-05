#!/usr/bin/env bash
# Write /opt/healthsync/.env from SSM parameters under /healthsync/config/.
# Parameter /healthsync/config/OWNER_PASSPHRASE_HASH becomes HEALTHSYNC_OWNER_PASSPHRASE_HASH=...
# POSTGRES_PASSWORD and HEALTHSYNC_DOMAIN keep their names.
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
OUT="${1:-/opt/healthsync/.env}"
TMP="$(mktemp)"
chmod 600 "$TMP"
aws ssm get-parameters-by-path --region "$REGION" --path /healthsync/config/ --with-decryption \
  --query 'Parameters[].[Name,Value]' --output text |
while IFS=$'\t' read -r name value; do
  key="${name##*/}"
  case "$key" in
    POSTGRES_PASSWORD|HEALTHSYNC_DOMAIN) ;;
    *) key="HEALTHSYNC_$key" ;;
  esac
  # Bash, Docker Compose and systemd all read this file. Single quotes keep values with
  # spaces, parentheses or $ (the passphrase hash) literal in all three. None of them can
  # escape a single quote inside one, so such a value is skipped.
  if [[ "$value" == *"'"* ]]; then
    echo "fetch-env: skipped $name, its value contains a single quote" >&2
    continue
  fi
  printf "%s='%s'\n" "$key" "$value"
done > "$TMP"
{
  echo "HEALTHSYNC_TOKEN_STORE='ssm'"
  echo "HEALTHSYNC_AWS_REGION='$REGION'"
} >> "$TMP"
install -m 600 "$TMP" "$OUT"
rm -f "$TMP"
