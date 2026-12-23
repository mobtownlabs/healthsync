# Open sign-up and Claude on the operator's key: plan

> For agentic workers: executed inline (superpowers:executing-plans). Steps are test first.

**Goal:** anyone can create an account from the website and both apps, Claude runs on the operator's
key through one module, and the app shows the walkthrough after sign-in when a step is missing.

**Spec:** `docs/superpowers/specs/2026-12-23-open-accounts-design.md`

## Global constraints

- Public repo: made-up data only in tests; no secrets in code, tests or logs. Log lines about Claude
  name the task and error type, never meal text.
- UI and docs text: no colons or double hyphens used as dashes.
- Every UI change is checked in light and dark mode (app and website).
- Auth stays fail closed. Throttles are per email and per IP, never global.
- `run_sql` cannot read the new table.

## Task 1: Claude in one place, on the operator's key, with lasting limits

Files: `src/healthsync/ai.py` (new), `db/models.py` (`AiUsage`), migration `0019_ai_usage`,
`config.py`, `meal_ai.py`, `meal_tags.py`, `meals.py`, `meal_photo.py`, `meal_text.py`,
`meal_estimate.py`, `uploads.py`, `cli.py`, tests `tests/test_ai.py`.

- `ai.client(task) -> (client, model)`: raises `ai.Unavailable` when no operator key or provider
  unknown. `ai.TASKS = ("photo", "text", "estimate", "tags", "nutrition")`; settings
  `ai_provider = "anthropic"`, `ai_model_<task>` defaulting to `meal_tag_model`.
- `ai.allow(task) -> None` raises `ai.Limited(per_person: bool)` when the person's daily limit for
  the task (`LIMITS`) or the server's `ai_daily_limit` is reached; counts the call first.
- `ai.record(task, usage)` adds input and output tokens to today's row.
- `AiUsage(UserOwned)`: `id, day (Date), task String(16), calls, input_tokens, output_tokens`,
  unique `(user_id, day, task)`.
- `api_key_for_current_user`, `check_api_key`, `API_KEY_NAME` use removed from callers; the
  in-memory throttles of photo, text and estimate are replaced by `ai.allow`.
- `healthsync forget-api-keys [--yes]`: counts saved per-person keys; deletes only with `--yes`.
- Tests: every account (not only admins) gets meal help with the operator key; no key gives
  `Unavailable` and a plain message; limits persist across a new "process" (fresh module state);
  server-wide limit; usage rows carry token counts; model per task comes from settings; the
  forget command's dry run deletes nothing.

## Task 2: no key anywhere a person sees

Files: `accounts.py` (`sign_up` without key, `has_api_key`, `save_api_key` removed),
`web/api.py` (`Me.has_api_key` always true and deprecated, `PUT /me/api-key` 400, `SignUp.api_key`
optional and ignored), `web/accounts_pages.py`, `mailer.py`, `charts.py`, app `ProfileScreen.tsx`,
`MealPhoto.tsx`, `reviewState.ts`, `docs/api.md`, openapi and schema.

- Tests: sign-up from an invite needs no key; profile page has no key card; the API answers as above;
  the app Profile screen has no key form; the photo notice names healthsync's agreement.

## Task 3: open sign-up on the server

Files: `accounts.py` (`start_signup`, `confirm_signup`), `mailer.py` (code and already-registered
texts), `web/accounts_pages.py` (`/signup`, `/signup/<pending>`), `web/app.py` (link on `/login`),
`mcp_server/app.py` (link on `/mcp-login`, `create=1` redirect, `prompt=create` on `/authorize`),
`config.py` (`signup_code_on_page`), tests `tests/test_signup.py`.

- Pending sign-ups are `oauth_grants` stashes (`signup`, 15 minutes) holding email, name, password
  hash, code hash, tries, and the OAuth request id.
- Confirming creates the account (UTC zone, terms version, SQL views), then signs in the website
  session, or completes the OAuth request and redirects to its client.
- Tests: full web sign-up; wrong code five times ends the pending sign-up; an existing email gets the
  "already have an account" email and the same page; no mail and no flag refuses; throttle per IP and
  email; the app flow returns to the app redirect with a code that `/token` accepts; `/mcp-login`
  shows the link and `create=1` goes to the form; `prompt=create` on `/authorize` lands on the form.

## Task 4: the app

Files: `WelcomeScreen.tsx`, `auth/signIn.ts`, `auth/AuthProvider.tsx`, `app/_layout.tsx`,
`SetupScreen.tsx`, tests.

- Welcome has "Create an account" (testID `create-account`), which signs in with `prompt=create`.
- After a fresh sign-in, setup shows when `GET /setup` has a missing item, or the phone supports
  Apple Health or Health Connect and this phone is not connected. Finish or Skip clears it.
- Tests for both, plus the layout guard.

## Task 5: terms, docs, release prep

Files: `legal.py`, `CLAUDE.md`, `docs/*.md`, `apps/app` version, e2e scripts if their text changed.

- Terms and Privacy as the spec says; `TERMS_VERSION` bumped.
- Final whole-branch review, dark and light screenshots of the new pages and the Welcome screen.
