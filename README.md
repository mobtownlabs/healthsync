# healthsync

Personal health data service. Pulls Oura, Garmin and CGM glucose into Postgres on a schedule,
keeps a medication dose log and lab results, and (later) exposes it all to Claude through a
private MCP connector.

Build plan: https://claude.ai/artifact/Nf9ufWMTqJPEzECVwAU54i

## Status

| Piece | State |
| --- | --- |
| Postgres schema (glucose, events, doses, labs, raw provider docs) | done |
| Dexcom Clarity CSV import | done, tested on a real 90-day export |
| Medication dose log (CLI) | done |
| Oura OAuth2 + sync of v2 collections | done, needs a live Oura app to test |
| Garmin Personal API collector | next |
| AWS (CDK, EC2, SSM, S3) and GitHub Actions deploy | next |
| Flask endpoints (OAuth callback, glucose upload, dose form) | next |
| MCP server | next |

## Local setup

```bash
uv venv && uv pip install -e ".[dev]"
docker compose -f deploy/docker-compose.yml up -d
healthsync init-db
healthsync import-clarity ~/Downloads/Clarity_Export_*.csv
healthsync glucose-weekly
healthsync dose add examplemed --mg 2.5 --when 2026-12-01T08:00
```

### Oura

1. Create an API application at https://cloud.ouraring.com/oauth/applications with redirect
   URL `http://localhost:8080/oauth/oura/callback`.
2. Put the client ID and secret in `.env` (never commit it):
   `HEALTHSYNC_OURA_CLIENT_ID=...` and `HEALTHSYNC_OURA_CLIENT_SECRET=...`
3. `healthsync oura-auth`, then `healthsync oura-sync --start 2021-12-30` to backfill.

Oura rotates refresh tokens on every refresh, so the token store saves each new one before
use. Locally tokens live in `~/.healthsync/tokens`; on AWS set `HEALTHSYNC_TOKEN_STORE=ssm`.

Oura's API has no GLP-1 dose, meal or glucose data. Doses go in through `healthsync dose add`.

## Tests

```bash
pytest
```
