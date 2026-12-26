# healthsync

A personal health data service. It pulls Oura, Garmin, Dexcom Stelo and FreeStyle Libre (CGM) data into
Postgres on one small AWS instance, and exposes it to Claude through a private MCP connector.
Anyone can create an account (email confirmed with a code), or be invited; sign-in is email and password or a passkey. Every user's data, tokens and Claude connection
are keyed to their account. The data is personal health information, so treat it that way.

**Start here:** if `private/HANDOFF.md` exists, read it for the owner's current status, setup steps, backlog and preferences. Keep it updated as items close. The `private/` folder is gitignored.

**This repo is public.** Never commit personal details: names, medications, appointments, health values, account IDs, hostnames or anything else that identifies the owner. They belong in `private/`, a local `.env`, or SSM parameters under `/healthsync/config/` (`OWNER_NAME`, `MEDICATIONS`, `TIMEZONE`). Test fixtures use made-up data.

## Layout

- `src/healthsync/collectors/`: one module per source.
  - `oura.py`: OAuth2. Refresh tokens rotate, so save before use.
  - `garmin.py`: Personal API key, exchanged for a 24 h bearer token.
  - `strava.py`: OAuth2 for people without Garmin (or as an extra). Refresh tokens rotate, so save before use. Activities only, with a field whitelist; disconnect deletes the rows. Brand assets in `web/static/strava/` are Strava's own.
  - `garmin_bp.py`: blood pressure (Index BPM) through the unofficial `garminconnect` library, the only Garmin source not on the official API. Tokens from `healthsync garmin-login` live in the token store as `garmin_connect` and are saved back after each refresh. Never store the Garmin password.
  - `libre.py`: FreeStyle Libre glucose through LibreLinkUp, Abbott's unofficial caregiver API. The person shares with a LibreLinkUp account and signs in once; the password goes to Abbott and is never stored, only the ticket (token store `libre`, saved again when Abbott renews it). The account must follow exactly one person, checked at sign-in and every sync. `HEADERS` and `VERSION` hold what Abbott requires since October 2025. LibreLinkUp keeps 12 hours, so `healthsync sync-libre` runs every 5 minutes on `healthsync-libre.timer`, apart from `sync-all`. At most one reading per 4 minutes.
  - `clarity_csv.py`: CGM readings and events.
  - `clarity_pdf.py`: meal descriptions, which the CSV lacks.
  - `labs_csv.py`: lab results from a CSV.
- `src/healthsync/tenancy.py`: who the current user is. Every personal table uses the `UserOwned` mixin; once `install()` runs, ORM queries are filtered to the current user, new rows get their `user_id`, and a query with no user raises `NoUser` (fail closed). Core inserts stamp rows with `owned()`. `current_profile()` gives the user's sex, birth date, height, time zone, medications and drug aliases. `user_token_store()` keeps each user's tokens under `u<id>/`.
- `src/healthsync/accounts.py`: users, password checks (12 characters minimum) and sign-in, profile updates, invite and password reset tokens (only hashes stored, one use), data export and account deletion. A session stores `password_version`, so changing a password signs out other browsers; a reset also ends Claude sign-ins.
- `src/healthsync/passkeys.py`: passkeys (WebAuthn) around Duo Labs' `webauthn` library. Options and verification for adding a passkey and signing in, single-use challenges in `oauth_grants` (300 seconds, bound to the website session or the `/mcp-login` request), the `passkeys` table, and `app_link`, the app's single-use two-minute link to the Passkeys page. Removing a passkey is `accounts.remove_passkey`, because it can turn password sign-in back on.
- `src/healthsync/web/accounts_pages.py`: open sign-up (`/signup`, then `/signup/<pending>` for the 6-digit code emailed by `accounts.start_signup`; nothing is created until `confirm_signup`, and an address that has an account gets an email saying so, never a different page), sign-up from an invite, Profile, Forgot password, password reset, and the Admin page. Without email, sign-up is closed unless `SIGNUP_CODE_ON_PAGE` (development and end-to-end tests only). With `?request=`, a waiting sign-in from the app or Claude is completed with the new account, so the app's tab returns signed in. `/mcp-login` links there, and `prompt=create` on `/authorize` (`mcp_server.app.CreatePrompt`) opens it directly.
- `src/healthsync/web/passkeys_pages.py`: passkey sign-in on `/login`, the offer to add a passkey after a password sign-in, and the Passkeys page (add, rename, remove, and the password sign-in switch). `/passkeys/open/<token>` is the app's link from `POST /api/v1/passkeys/session`. It spends the token, opens a session limited to the Passkeys page for 15 minutes, and redirects to `/passkeys`. Every other page (`login_required`) treats that session as signed out; only `passkeys_login_required` accepts it. Adding a passkey, removing one and turning password sign-in off need a sign-in or confirmation (password or passkey) in the last 10 minutes on that session (`proved_at`); the app's link never counts. Caddy's logs replace the token. The browser side is `web/static/passkeys.js`.
- `src/healthsync/mailer.py`: invite and reset email through Amazon SES, only when `EMAIL_SENDER` is set; otherwise pages show the link to copy. The CDK stack creates the SES domain identity when the `emailDomain` context is set.
- `src/healthsync/sql_sandbox.py`: `run_sql`. On Postgres each user gets a schema `hs_u<id>` of views over their rows and a NOLOGIN role `hs_read_u<id>`; queries run read only, as that role, with a 10 second timeout.
- `src/healthsync/db/models.py`: SQLAlchemy models.
  - Raw provider JSON lives in `raw_records`.
  - Account tables: `users`, `invites`, `password_resets`, `passkeys` (public keys only).
  - Typed tables: `ai_usage` (Claude calls and tokens per person, day and task, never content; not in `run_sql`), `glucose_readings`, `health_events`, `hidden_meals`, `medication_doses`, `lab_results`, `blood_pressure`, `phone_samples` (Apple Health and Health Connect, from the app), `uploads`, `sync_state`, and the OAuth tables.
- `src/healthsync/db/glucose.py`: `store_readings`, the one way imported glucose is stored (Clarity and Libre), under the dedupe rules.
- `src/healthsync/db/dedupe.py`: the duplicate rules (events, doses, glucose, blood pressure, Garmin weigh-ins). Imports, the phone ingest, migration 0002 and `healthsync dedupe-report` all use it.
- `src/healthsync/db/migrations/`: Alembic. `healthsync migrate` applies them; a pre-Alembic database is stamped at 0001 first.
- `src/healthsync/uploads.py`: detects an upload's type from its content, and `handle_upload`, the one import path (type check, S3 archive, import, meal grouping, upload log) for the web Upload page and `POST /api/v1/uploads`.
- `src/healthsync/connections.py`: Oura and Garmin connection status with lights, the Garmin key, the Garmin blood pressure sign-in steps, the FreeStyle Libre sign-in and Oura sign-in for the web page and the API. Strava and Libre are `OPTIONAL`: unconnected, they stay out of the overall light. An Oura sign-in started in the app keeps its state on the server (`oura_state` grant, tied to the user and app session). The callback never stores tokens for it, it hands the code back to the app, which finishes with `POST /api/v1/connections/oura/finish` and its own token, so a shared link cannot connect someone else's Oura account.
- `src/healthsync/charts.py`: chart specs for the web Charts tabs (Glucose, Meals, Body and fitness, Labs), built from `queries.py` on every page view. `web/static/charts.js` draws them as SVG with no dependencies; `charts.css` holds the light and dark palette.
- `src/healthsync/labs.py`: lab results. Standard analyte names (`ANALYTES`, the one list everything uses), row checks, `add_results` for the `add_lab_results` MCP tool, and `guide()`, which renders `prompts/lab_extraction.md` for a CSV file or for the MCP tools.
- `src/healthsync/lab_references.py`: guideline zones for the Labs charts (ADA, NCEP ATP III, NLA, ACG, KDIGO, AUA, Endocrine Society, NIH ODS, WHO, AHA/CDC), each with its source and URL. Charts shade a result only when its units match; sex-specific zones use the `SEX` setting. Entries marked "lab interval" are a reference lab's range where no association sets a threshold.
- `src/healthsync/body_references.py`: researched healthy ranges for the Body and fitness and Glucose charts (CDC/NHLBI BMI, Gallagher body fat, Garmin/Cooper VO2 max, Oura and Fitbit population heart rate and HRV, NSF sleep, HHS activity, 2025 AHA/ACC blood pressure, CGM studies of people without diabetes). `zones_for(metric, settings)` personalises them with `SEX`, `BIRTH_DATE` and `HEIGHT_CM`.
- `src/healthsync/ingest.py`: `POST /api/v1/ingest`, samples the app reads from Apple Health (HealthKit) or Health Connect. Checks each sample on its own (unknown types are rejected one by one), converts units, stores them in `phone_samples` keyed by `(user_id, platform, external_id)` so re-sends are duplicates, copies glucose into `glucose_readings` and blood pressure through `vitals`, keeps one `uploads` row per platform and local day (`apple_health_app`, `health_connect_app`) that later batches add their counts to, and marks `sync_state` on every batch, whose light turns amber after 2 days without a batch. See `docs/api.md`.
- `src/healthsync/schedules.py`: medication schedules (`medication_schedules`), the next due time from the last dose (wall-clock arithmetic with zoneinfo, so DST is safe), state, countdown, the reminder plan the app schedules as local notifications, and suggestions from dose history. Used by the Doses page, `GET /api/v1/doses/status`, the dashboard's `next_dose` and the `dose_schedule` MCP tool.
- `src/healthsync/vitals.py`: blood pressure readings for the `add_blood_pressure` MCP tool and `POST /api/v1/blood-pressure` (Garmin's Personal API has no blood pressure endpoint). `labs.add_and_log` and `vitals.add_and_log` store rows and write the upload log for both.
- `src/healthsync/setup.py`: the first sign-in checklist (about you, a data source, phone health data, Claude), read from the profile, connections, uploads, `sync_state` and Claude sign-ins. `setup_done_at` and `setup_card_hidden_at` on `users` are set one way by `mark`. Migration 0015 marks every account that existed as done. Used by `GET` and `POST /api/v1/setup` and `Me.setup_done`.
- `src/healthsync/meal_tags.py`: groups meal descriptions into foods, then foods into broad groups (`food_groups` table), with the Claude API (only descriptions and tag names are sent). The meal chart shows both tiers. Runs after Clarity uploads and via `healthsync group-meals`; skipped when `ANTHROPIC_API_KEY` is not set.
- `src/healthsync/meals.py`: meals logged in healthsync (the `log_meal` MCP tool, with `change_meal` and `delete_meal` to correct one, `POST /api/v1/meals` and the Meals tab of the website), as `health_events` whose source is `web`, `app` or `mcp`. Saves first, then tags. `store` and `absorb_imported` join a logged meal to the same meal from Clarity in either order; the joined Clarity time is kept in `subtype` (see `Join`), so re-imports and edits stay consistent. Only these meals can be changed or deleted.
- `src/healthsync/saved_meals.py`: saved meals, meals logged here with approved foods in the last 90 days, offered again (`GET /api/v1/meals/saved`, the app's meal form, the website's Meals page). Computed from `health_events` on every read: logs with the same foods and amounts are one entry (`meal_key`), grouped as breakfast, lunch, snack or dinner by their usual time (`meal_time`). Only hidden ones are stored (`hidden_meals`, not in `run_sql`). Logging one again sends its foods and `from_meal`, and `meals.store` copies the earlier meal's food tags when the foods are the same, so it makes no Claude call.
- `src/healthsync/ai.py`: Claude for meal help in one place. The operator's key (`ANTHROPIC_API_KEY`) for every account, `AI_PROVIDER` (only `anthropic`), a model per task (`AI_MODEL_<TASK>`, else `MEAL_TAG_MODEL`), and daily limits per person (`LIMITS`) and per server (`AI_DAILY_LIMIT`) counted before each call in `ai_usage`, with token counts. Callers pass their database session when they hold one. `healthsync forget-api-keys` counts, and with `--yes` deletes, keys people saved before.
- `src/healthsync/assistants.py`: the AI assistants that may sign in to the MCP server (Claude, ChatGPT, Gemini, Grok, Meta Muse), each with its exact return addresses or a tight pattern, its name, and its setup steps. Sign-in accepts only these plus `MCP_ALLOWED_REDIRECTS` (localhost by default) and logs a refused address by host only. `guides()` is the one copy of the steps, shown by the app's walkthrough, its Connections screen and the website. `queries.claude_connection` names the connected assistants.
- `src/healthsync/meal_photo.py`: `POST /api/v1/meals/describe-photo`, a suggested meal description from a photo. The photo stays in memory (JSON base64, because form uploads spool to disk), is redrawn as a new JPEG so no metadata leaves, and is never stored or logged. At most 30 calls a day per person (`ai.LIMITS`). The app side is `apps/app/src/components/meals/MealPhoto.tsx` and `src/lib/mealPhoto.ts`.
- `src/healthsync/meal_text.py`: reads meals and times from a sentence for the app's meal form. Claude gets only the words, and the dates are worked out here. `meal_photo.py` does the same for a photo. Both call Claude through `meal_ai.py`.
- Nutrition estimates are kept food by food in `health_events.est_foods`, with their sums in the `est_` columns. `queries.meal_days` adds up each day on every read, so totals are never stored.
- `src/healthsync/queries.py`: every read query. `home_highlights` builds the home page tiles (each measure's latest 7 days against the 4 weeks before, judged by direction or by distance to its healthy range); it is part of `dashboard`, which the website and the app share. The MCP tools, the web UI and the API all call it, so add new metrics here first. `dashboard()` is the home page's data. `SOURCE_PRIORITY` says which source wins a measure on a day (Oura, then Garmin, then the phone for sleep, HRV, resting heart rate and SpO2; Garmin, then the phone for steps, VO2 max and weight; Clarity, then Libre, then the phone for glucose; cuff and manual, then the phone for blood pressure). The daily series pick one source per day with `_prefer` and tag rows with `source`.
- `src/healthsync/mcp_server/`:
  - `app.py` holds the tools and the `/mcp-login` sign-in page, worded for the AI assistant that is asking (named from its return address) or for the app.
  - `passkey_login.py` is passkey sign-in on `/mcp-login` and the offer to add a passkey after a password sign-in. The offer keeps the signed-in person under a random single-use offer token, never under the request id in the URL.
  - `oauth.py` is the OAuth 2.1 server for AI assistants and the app. It allows dynamic registration only for known assistants' return addresses (`assistants.py`) and `MCP_ALLOWED_REDIRECTS` and stores hashed codes and tokens. The app is the built-in public client `healthsync-app` (PKCE, redirects from `APP_ALLOWED_REDIRECTS`). Tokens carry their resource. The app's are for `/api/v1` only, Claude's for `/mcp` only. Each sign-in is a session (`family`) kept across refreshes, so signing out ends just that one.
- `src/healthsync/recent.py`: the recent view on Home (`GET /api/v1/recent`). `recent_view` builds the glucose, sleep, activity and meals cards, each a ladder of today, 3, 7 and 30 days (the usual) with a verdict, from `queries.py` helpers, plus a summary sentence and a sync warning. Now is the person's local time with the zone dropped.
- `src/healthsync/web/app.py`: Flask UI for uploads, the dose log, connections and status. It uses the same passphrase, plus CSRF on every POST.
- `src/healthsync/web/api.py`: the JSON API at `/api/v1` for the app (see API below).
- `src/healthsync/web/api_models.py`: response models for the health data endpoints. They describe what `queries.py` returns and convert nothing. When a query's fields change, change its model too. `tests/test_api_models.py` fails when they differ.
- `scripts/local_server.py`: `healthsync web` and `healthsync mcp` joined on one local address, as Caddy does in production, so the app can sign in during development. Outside `src/` on purpose, so it is never in the production image.
- `apps/api/openapi.json`: the API's OpenAPI 3.1 document, generated by `healthsync openapi`. The app builds its typed client from it.
- `src/healthsync/web/readout_page.py`: the printable `/readout` page, from `queries.visit_readout` (also the `visit_readout` MCP tool), a summary of the last 30, 90 or 180 days for a clinician.
- `src/healthsync/visit_report/`: the clinician visit report, a PDF made from a person's questions, symptoms and goals (`visit_reports`, inputs only) and their data.
  - `reports.py`: the inputs, their limits and storage. `facts.py`: the numbers, all from `queries.py`. `document.py`: fixed rules that write the text. They state what the data shows, never a cause or a diagnosis, and say nothing when there is too little. `pdf.py` and `charts.py`: layout and drawing with ReportLab (no browser, about 40 MB over the web worker), fonts in `fonts/` (Source Serif 4 and Source Sans 3, OFL).
  - The PDF is made on request and never stored. No health data goes to any API. Text Claude supplies is escaped and marked as added.
  - Used by `web/visit_report_pages.py` (`/visit-reports`), `web/visit_reports_api.py` and the `make_visit_report` tool in `mcp_server/visit_report_tool.py`. A new statement needs a test in `tests/test_visit_report.py` that checks its numbers against the query.
- `src/healthsync/jobs.py`: `sync-all`, run by the systemd timer. A source with no successful sync yet (Oura, Garmin) pulls `FIRST_SYNC_DAYS` (90) instead of 3, and connecting one starts that first sync on a background thread (`start_first_sync`); tests replace `jobs._background` (conftest).
- `deploy/`: Dockerfile stack and the scripts that run on the instance.
  - Containers: `docker-compose.yml` with the `prod` profile.
  - Caddy: `Caddyfile`.
  - `fetch-env.sh` builds `.env` from SSM.
  - `remote-deploy.sh` runs on the instance during each deploy.
  - `backup.sh` dumps the database nightly to S3.
  - Timers live in `systemd/`: the twice-daily sync, the 5-minute Libre sync and the nightly backup.
- `infra/`: AWS CDK (TypeScript). It creates the VPC, instance, Elastic IP, S3 bucket, SSM parameters and the GitHub OIDC deploy role.
- `.github/workflows/`:
  - `ci.yml` runs ruff, pytest, tsc and cdk synth. Its `browser` job runs `tests/browser`, passkeys in Chromium with its virtual authenticator against a whole server with made-up data, when the server, its pages or that test change. To run it locally, `pip install -r tests/browser/requirements.txt`, then `python -m playwright install chromium` (or set `PLAYWRIGHT_BROWSERS_PATH` to a folder that already holds Chromium), then `pytest tests/browser -q`. The normal suite skips it when Playwright is not installed.
  - `android.yml` builds the Android app and tests it on an emulator when a pull request changes the app.
  - `ios.yml` builds the app for the iPhone simulator (no EAS or signing) and, with Maestro, signs in and connects Apple Health when a pull request changes the app (`apps/app/scripts/ios-e2e/`).
  - `deploy.yml` runs on green CI on main: it uploads a tarball to S3, then SSM Run Command runs `remote-deploy.sh`.

## Task tracking (beads)

The plan lives in beads (`bd`, issue prefix `hs-`). It is public, like the rest of the repo.

- The task data is on the `beads-sync` branch; `main` holds only `.beads/` configuration. Task updates never go through a pull request or trigger a deploy.
- On a new machine: clone, run `bd init` (it finds the tasks), and do not commit the `AGENTS.md` that `bd init` writes. This file is the guide.
- Work: `bd ready` shows what can start, `bd update <id> --status in_progress` claims it, `bd close <id>` finishes it, and `bd sync --full` publishes changes to `beads-sync`.
- Never put personal health details, names, hostnames, account IDs or anything secret in a task. Those belong in `private/HANDOFF.md`.

## healthsync app

`apps/app/` is the app for iOS, Android and the web (Expo, React Native, TypeScript, Expo Router). Its web build will later replace the Flask pages, served from the same origin. Published by Green Mountain Systems AI Inc.; bundle and package id `ai.greenmountainsystems.healthsync`, scheme `healthsync` (sign-in returns to `healthsync://auth/callback`, Oura to `healthsync://oura/callback`). See `apps/app/README.md`.

- It talks only to `/api/v1`. Types come from `apps/api/openapi.json` (`npm run api:types` writes `src/api/schema.ts`; CI fails when it is stale). If the app needs something the API lacks, change the API first.
- Routes are in `src/app/`, screens in `src/screens/`, the design system in `src/components/ui/` and `src/theme/` (the web palette, light and dark, status colours always with a text label).
- Sign-in is OAuth 2.1 with PKCE as `healthsync-app` (`src/auth/`). Tokens live in expo-secure-store on phones and in memory plus sessionStorage on the web. A 401 refreshes once and retries, then signs out.
- The server URL comes from `EXPO_PUBLIC_API_URL`, defaulting to `http://localhost:8080`. No real hostnames in the app's code.
- Admin shows only for owners and admins (`src/navigation/tabs.ts`). Hide a tab with `tabBarButton: () => null`, never `href: null`, which removes the route so its URL falls back to Home.
- Charts (hs-kuc.5), uploads from the app (hs-kuc.10), Apple Health and Health Connect, notifications and store release are separate tasks. The Readout screen and its printed page are both drawn from `src/readout/document.ts`, which mirrors `web/readout_page.py`, so change the two together.
- Checks, run in CI's `app` job: `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm test`, `npm run api:check`, `npx expo export --platform web`. The Deploy workflow does not build or ship the app.
- The Android workflow builds a release APK and uses it on an emulator, signed in to a real server with made-up data (`apps/app/scripts/android-e2e/`, see the app's README). It matches screens on visible text, so update it when you change a title or button it uses.

## Commands

```bash
pip install -e ".[dev]"
pytest -q
ruff check src tests
docker compose -f deploy/docker-compose.yml up -d db   # local Postgres
healthsync migrate     # schema; also run on every deploy
healthsync dedupe-report   # what the dedupe rules would remove, changes nothing
healthsync group-meals     # tag meal descriptions with foods and groups (needs the Claude API key); --redo starts over
healthsync import-clarity export.csv && healthsync import-clarity-pdf report.pdf
python scripts/local_server.py   # website, API and sign-in on http://localhost:8080, for development
healthsync web        # http://127.0.0.1:8080, without sign-in for the app
healthsync mcp        # http://127.0.0.1:8081/mcp
healthsync openapi    # rewrite apps/api/openapi.json after changing the API
cd infra && npm ci && npx cdk synth
cd apps/app && npm ci && npm run web   # the app in a browser, http://localhost:8090
```

Tests use SQLite through the `db` fixture in `tests/conftest.py`, so they need no Postgres.

## API

The Expo app (iOS, Android, web) uses `/api/v1`, documented in `docs/api.md`. Its web build will replace the Flask pages, so the API must cover every website feature; Flask keeps the API, OAuth, MCP and a few server pages.

- Sign-in is OAuth 2.1 with PKCE through `/authorize` and `/token` as the client `healthsync-app`. The API accepts only bearer tokens of that client for the resource `{PUBLIC_URL}/api/v1`, binds the token's user with `tenancy.as_user`, and never reads the cookie (so no CSRF). Anything else gets 401.
- Declare endpoints with `@endpoint` in `web/api.py`, with pydantic models for the query, body and response. Endpoints call shared functions in `queries.py`, `accounts.py`, `charts.py`, `connections.py`, `uploads.py`, `labs.py` or `vitals.py`. When a web page has logic the API needs, move it into one of those and have both call it.
- Errors are `{"error": {"code", "message"}}`. Permission refusals raise `accounts.PermissionDenied` (403); other `AccountError`s and validation problems are 400. In tests every response is validated against its declared model.
- After any API change run `healthsync openapi` and commit `apps/api/openapi.json`. `tests/test_api.py` fails when they differ, and checks that no token reads another user's data.

## Rules for changes

- Never commit health data or personal details (see the note at the top). `*.csv`, `*.pdf` and `*.sqlite` are gitignored. Keep it that way.
- Secrets come only from SSM under `/healthsync/config/` and `/healthsync/tokens/`, or from a local `.env`. Never put them in code, tests or logs.
- Keep both auth paths fail-closed. Sign-in throttling is per email and per IP (`security.throttle`), never global, so one person's guesses cannot lock out others. With an empty `HEALTHSYNC_OWNER_PASSPHRASE_HASH`, no one can sign in.
- `run_sql` must stay read-only, and it must not be able to read the `oauth_*`, `users`, `invites`, `password_resets` or `passkeys` tables, or another user's rows.
- Every new table of personal data uses `UserOwned`, and every unique constraint on it starts with `user_id`. Code that must see every user (migrations, account deletion) wraps itself in `tenancy.unscoped()` and sets `user_id` itself. CLI commands act as the first admin unless `--as email` says otherwise.
- New MCP tools:
  - Read-only tools get `READ` annotations.
  - Tools return plain dicts and lists, built by `queries.py`.
- Schema changes go through Alembic, every one of them:
  - Change `models.py`, then add a revision under `db/migrations/versions/` (`alembic revision --autogenerate` with the config from `db/migrate.alembic_config()`, then read and fix what it wrote).
  - `tests/test_migrations.py` fails if the migrated schema and the models disagree.
  - A migration that deletes data must have a dry-run count first. Run it against production and show the owner before deploying.
- Duplicates: follow the rules in `db/dedupe.py`. Events of one kind within 2 minutes are one event. A Clarity meal and a meal logged in healthsync within 30 minutes are one meal when their descriptions overlap or one has none. Doses of one drug within 6 hours are one dose, and drug names go through `queries.normalize_drug` (aliases come from the `DRUG_ALIASES` setting, never from code). Glucose from different devices within 2 minutes is one reading, Clarity wins, and phone glucose only fills gaps. A phone blood pressure reading within 5 minutes of another gives way to it. Change source order only in `queries.SOURCE_PRIORITY`.
- Every web upload attempt is recorded in `uploads`, failures included.
- Charts read live data and never call an API. Follow the dataviz rules: one y-axis per chart, a legend for two or more series plus direct labels, a table view, hover tooltips, and dark mode from its own validated steps.
- Garmin endpoints that take query parameters are listed in `garmin.QUERY_ENDPOINTS`. Their parameter names are unverified, so check them against the first live sync.
- Writing style for docs and UI text: no colons or double hyphens used as dashes. Use a comma or a new sentence.
