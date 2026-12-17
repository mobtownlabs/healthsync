---
title: Development
nav_order: 8
---

# Development

## Run it locally

```bash
pip install -e ".[dev]"
cp .env.example .env                                   # then fill in what you need
docker compose -f deploy/docker-compose.yml up -d db   # local Postgres
healthsync migrate
healthsync create-user --email you@example.com --admin
python scripts/local_server.py   # http://localhost:8080
```

`scripts/local_server.py` runs `healthsync web` (the website and the API) and `healthsync mcp` (Claude's tools, and sign-in for Claude and the app) and joins them on one address, as Caddy does in production. The app can then sign in with nothing else to set. It is for development only. To run one of the two alone, use `healthsync web` (http://127.0.0.1:8080) or `healthsync mcp` (http://127.0.0.1:8081/mcp).

Tests use SQLite and need no Postgres or network:

```bash
pytest -q
ruff check src tests
cd infra && npm ci && npx cdk synth
```

## How it fits together

| Part | Where |
|---|---|
| Collectors for Oura, Garmin, Garmin blood pressure, Clarity CSV and PDF, and lab CSVs | `src/healthsync/collectors/` |
| Database models and Alembic migrations | `src/healthsync/db/` |
| Per-account isolation (the current user, query filtering, per-user tokens) | `src/healthsync/tenancy.py` |
| Accounts, invites, resets, export and deletion | `src/healthsync/accounts.py` |
| Every read query, shared by the web app and Claude's tools | `src/healthsync/queries.py` |
| Chart specs and healthy ranges | `charts.py`, `lab_references.py`, `body_references.py` |
| Meal grouping and nutrition estimates with Claude | `src/healthsync/meal_tags.py` |
| Describing a photo of a meal with Claude | `src/healthsync/meal_photo.py` |
| Logging meals, and joining them to the same meal from Clarity | `src/healthsync/meals.py` |
| Web app (Flask) | `src/healthsync/web/` |
| Claude connector (MCP server with OAuth 2.1, also the app's sign-in) | `src/healthsync/mcp_server/` |
| JSON API for the app, and its OpenAPI document (see [App API](api.html)) | `src/healthsync/web/api.py`, `apps/api/openapi.json` |
| Containers, Caddy, timers and deploy scripts | `deploy/` |
| AWS infrastructure (CDK, TypeScript) | `infra/` |

`CLAUDE.md` in the repository has the detailed rules for changes, including how migrations, duplicates and charts must behave.

## Ground rules

- Never commit health data or personal details. Test fixtures use made-up data.
- Every new table of personal data uses the `UserOwned` mixin, so it is filtered per account.
- Schema changes go through Alembic; the tests fail if the migrations and models disagree.
- New Claude tools return plain data built in `queries.py`, and read-only tools are marked as such.

## Contributing

Issues and pull requests are welcome. CI runs the tests, lint and a CDK synth on every pull request.

healthsync is licensed under the [PolyForm Noncommercial License 1.0.0](https://github.com/mobtownlabs/healthsync/blob/main/LICENSE.md). Noncommercial use (personal, research, educational, charitable and government) is free. Commercial use needs a separate license from Green Mountain Systems AI Inc.; open an issue to ask. By submitting a contribution, you agree that Green Mountain Systems AI Inc. may use and license it under these terms and under its commercial licenses.
