#!/usr/bin/env bash
# Run an EAS command with the App Store Connect API key, read from SSM (/healthsync/release/) for
# this run only. The key is written to a private temporary file that is removed afterwards, and no
# account ID is kept in the repo. Examples:
#   store/with-apple-key.sh npx eas-cli build -p ios -e production
#   store/with-apple-key.sh npx eas-cli submit -p ios --latest --non-interactive
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
param() { aws ssm get-parameter --region "$REGION" --name "/healthsync/release/$1" "${@:2}" --query Parameter.Value --output text; }

KEY_FILE="$(mktemp)"
trap 'rm -f "$KEY_FILE"' EXIT
chmod 600 "$KEY_FILE"
param APPSTORE_KEY_P8 --with-decryption > "$KEY_FILE"

# eas.json's submit profile reads the ASC_ names; eas-cli's credential setup reads the EXPO_ ones.
export ASC_API_KEY_PATH="$KEY_FILE" EXPO_ASC_API_KEY_PATH="$KEY_FILE"
ASC_KEY_ID="$(param APPSTORE_KEY_ID)" ASC_ISSUER_ID="$(param APPSTORE_ISSUER_ID)"
export ASC_KEY_ID ASC_ISSUER_ID EXPO_ASC_KEY_ID="$ASC_KEY_ID" EXPO_ASC_ISSUER_ID="$ASC_ISSUER_ID"
EXPO_APPLE_TEAM_ID="$(param APPLE_TEAM_ID)"
export EXPO_APPLE_TEAM_ID EXPO_APPLE_TEAM_TYPE=COMPANY_OR_ORGANIZATION

"$@"
