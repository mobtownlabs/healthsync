# Setup walkthrough Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A skippable four-screen setup walkthrough on first sign-in, a Home checklist card until setup is complete, and a More entry to run it again.

**Architecture:** Two nullable timestamps on `users` (`setup_done_at`, `setup_card_hidden_at`), a small `src/healthsync/setup.py` that reports the checklist from existing connection and profile logic, `GET` and `POST /api/v1/setup`, and `Me.setup_done`. In the app, a `/setup` stack route gated by the root layout, the connect cards moved into a shared module, and a `SetupCard` on Home.

**Tech Stack:** Python 3.12, Flask, pydantic, SQLAlchemy, Alembic; Expo SDK 58, Expo Router (`Stack.Protected`), TypeScript, jest.

**Spec:** `docs/superpowers/specs/2026-12-21-setup-walkthrough-design.md` (read "Decisions made after the builder check").

## Global Constraints

- The repo is public. Made-up data only in tests and seeds.
- Every step is skippable; nothing blocks Home except the one redirect while `setup_done` is false.
- Existing accounts are marked done by the migration (timestamps only, nothing deleted).
- The connect flows are the Connections screen's own components, moved, not copied.
- Checklist keys exactly `profile`, `source`, `phone`, `claude`, in that order.
- Writing style for every UI string: no colons or double hyphens used as dashes.
- After any API change: `.venv/bin/healthsync openapi`, then in `apps/app` `npm run api:types`.
- App version stays 0.7.0 (this ships in the same release as the recent Home).
- Commits end with the two trailer lines:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_014nacBmyvH6LS9wZt8Dgvbh`.

## Review Focus

- An existing account signing in after the deploy must land on Home, never the walkthrough (Task 1 test `test_migration_marks_existing_users_done`, Task 3 test `existing account goes straight Home`).
- A person who closes the app on screen 2 sees the walkthrough again next launch; one who taps Skip setup does not (Task 3 tests).
- `GET /api/v1/setup` must not fail when the token store is unreachable; the source item reads as not done (Task 1 test `test_setup_survives_a_token_store_failure`).
- A web user never sees the phone item and the count is out of 3 (Task 4 test).
- Finishing the walkthrough must update `me.setup_done` without a restart, or the redirect would loop (Task 3 test `finish goes Home and stays`).

---

### Task 1: Server, columns, checklist and endpoints

**Files:**
- Modify: `src/healthsync/db/models.py` (`User.setup_done_at`, `User.setup_card_hidden_at`, both `DateTime(timezone=True)`, nullable)
- Create: `src/healthsync/db/migrations/versions/0015_setup.py` (adds both columns; sets `setup_done_at = now()` for every existing row)
- Create: `src/healthsync/setup.py`
- Modify: `src/healthsync/web/api.py` (`Me.setup_done`, `GET /setup`, `POST /setup`), `src/healthsync/web/api_models.py`, `docs/api.md`, `CLAUDE.md` (Layout line for `setup.py`), `apps/api/openapi.json`, `apps/app/src/api/schema.ts`
- Test: `tests/test_setup.py`, `tests/test_api.py`, `tests/test_migrations.py` if it needs the new revision

**Interfaces:**
- Produces:
  - `setup.status(session, user_id: int) -> dict` returning `{"done": bool, "card_hidden": bool, "items": [{"key": str, "title": str, "done": bool, "link": str}]}` with titles "About you", "Connect a data source", "Phone health data", "Use it in Claude" and links "setup/profile", "setup/source", "setup/phone", "setup/claude".
  - `setup.mark(user_id: int, done: bool = False, card_hidden: bool = False) -> None` (one way: sets a timestamp only when it is null).
  - `GET /api/v1/setup` → `SetupStatus`; `POST /api/v1/setup` body `SetupUpdate(done: bool | None, card_hidden: bool | None)` → `SetupStatus`; tag "Account".
  - `Me.setup_done: bool`.

- [ ] **Step 1: Write the failing tests**

```python
def test_items_follow_real_state(db):          # new user: all four not done
def test_profile_done_needs_sex_birth_date_and_height(db)
def test_source_done_by_connection_or_clarity_upload(db)   # Oura token, or uploads row kind clarity_csv/clarity_pdf status ok; garmin_bp alone is not
def test_phone_done_after_a_batch(db)          # sync_state row for health_connect or apple_health
def test_claude_done_with_a_live_sign_in(db)   # OAuthGrant for another client, unexpired
def test_mark_is_one_way(db)                   # mark(done=True) twice keeps the first timestamp
def test_setup_survives_a_token_store_failure(db, monkeypatch)  # store load raises -> source False, no exception
def test_migration_marks_existing_users_done(db)  # run the 0015 upgrade on a db with a user; setup_done_at is set
```

In `tests/test_api.py`: `GET /api/v1/setup` 200 with four items; `POST {"done": true}` then `GET /api/v1/me` has `setup_done` true; another user's state is separate (add `/setup` to the per-user checks).

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_setup.py tests/test_api.py -q -k setup`. Expected: FAIL.
- [ ] **Step 3: Implement.** `source` uses `connections.connected_sources` (wrapped in try/except, reading as not connected on failure) for oura, garmin, strava, plus an `uploads` query; `phone` uses `SyncState` rows for `queries.PHONE`; `claude` uses `queries.claude_connection`. New accounts created by `accounts.create` keep both columns null. Then regenerate OpenAPI and the app schema.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && (cd apps/app && npm run api:check)`. Expected: all pass.
- [ ] **Step 5: Commit** as "Setup: checklist, endpoints and the setup columns".

### Task 2: Move the connect cards into a shared module (app, refactor)

**Files:**
- Create: `apps/app/src/components/connections/index.tsx` (or one file per card under that folder) exporting `OuraCard`, `GarminCard`, `GarminBpCard`, `StravaCard`, and the helpers they need (`lightFor`, `lastSync`, `fixHint`, `ouraParams`, `stravaParams`, `CardProps`)
- Modify: `apps/app/src/screens/ConnectionsScreen.tsx` (imports them; behaviour unchanged)
- Test: existing `ConnectionsScreen.test.tsx` passes unchanged (only import paths may change)

- [ ] **Step 1:** Move the components and helpers; keep names and props.
- [ ] **Step 2: Run** `cd apps/app && npx jest src/__tests__/ConnectionsScreen.test.tsx && npm run typecheck && npm run lint && npm run format:check`. Expected: PASS with no test edits beyond imports.
- [ ] **Step 3: Commit** as "Connections: cards in a shared module".

### Task 3: The walkthrough route and the gate (app)

**Files:**
- Create: `apps/app/src/app/setup.tsx`, `apps/app/src/screens/SetupScreen.tsx`
- Modify: `apps/app/src/app/_layout.tsx` (tabs guarded by `signedIn && me?.setup_done !== false`; `setup` reachable when signed in), `apps/app/src/screens/MoreScreen.tsx` (item "Set up healthsync"), `apps/app/src/api/types.ts`
- Test: `apps/app/src/__tests__/SetupScreen.test.tsx`, `apps/app/src/__tests__/layoutGate.test.tsx` (or extend an existing layout test)

**Interfaces:**
- Consumes: `GET/POST /api/v1/setup`, `PATCH /api/v1/me`, `GET /api/v1/connections`, the shared cards from Task 2, `HealthConnectCard`, `useAuth().reloadMe`.
- Produces: route `/setup` with optional param `step` (`profile`, `source`, `phone`, `claude`) to open at a step (the Home card links use it; `phone` opens the source step with Health Connect first).

- [ ] **Step 1: Write the failing tests**
  - `it('walks the four screens with Next and shows 1 of 4 to 4 of 4')`
  - `it('Skip setup on the welcome screen marks done and goes Home')` (POST `{done: true}`, `reloadMe`, `router.replace('/')`)
  - `it('Finish marks done and goes Home and stays')` (after `reloadMe` resolves with `setup_done: true`, no redirect back)
  - `it('About you saves only what was filled')` (PATCH body has only changed fields; time zone prefilled from `Intl` when the profile is still UTC)
  - `it('Connect your data puts Health Connect first on Android and hides it on web')`
  - `it('Use it in Claude shows the connector address with a copy button and turns green when connected')`
  - Gate: `it('existing account goes straight Home')`, `it('new account opens setup')`, `it('setup from More runs it again without changing done')`.
- [ ] **Step 2: Run** `npx jest src/__tests__/SetupScreen.test.tsx src/__tests__/layoutGate.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** with the existing `Screen`, `Button`, `AppText` components. Copy from the spec for each screen. The Claude address comes from `GET /api/v1/connections` as the Connections screen shows it.
- [ ] **Step 4: Run** `npx jest && npm run typecheck && npm run lint && npm run format:check && npx expo export --platform web`. Expected: PASS.
- [ ] **Step 5: Commit** as "Setup: the walkthrough and its gate".

### Task 4: The Home checklist card (app)

**Files:**
- Create: `apps/app/src/screens/home/SetupCard.tsx`
- Modify: `apps/app/src/screens/home/HomeScreen.tsx` (above the recent cards; reloads with Home's refresh triggers)
- Test: `apps/app/src/__tests__/HomeScreen.test.tsx`

- [ ] **Step 1: Write the failing tests:** card shows "Finish setting up, 2 of 4 done" with the open items; tapping an item pushes `{ pathname: '/setup', params: { step } }`; Hide posts `{card_hidden: true}` and the card goes; the card is absent when every shown item is done or `card_hidden`; on web the phone item is not shown and the count is out of 3; the card shows even when `done` is true.
- [ ] **Step 2: Run** `npx jest src/__tests__/HomeScreen.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npx jest && npm run typecheck && npm run lint && npm run format:check`. Expected: PASS.
- [ ] **Step 5: Commit** as "Home: finish setting up card".

### Task 5: Emulator test and release note

**Files:**
- Modify: `apps/app/scripts/android-e2e/server.py` (the seeded account is marked done; add a second made-up account, not done), `apps/app/scripts/android-e2e/signed_in_test.py` (a step that signs in as the new account, taps Skip on each screen, then sees "Finish setting up" on Home; or, if a second sign-in is impractical in the script, opens Set up healthsync from More and walks it with Skip), `apps/app/store/release-notes/0.7.0.txt` (add one sentence: "New accounts get a short setup that connects their data and Claude.")

- [ ] **Step 1:** Make the changes; `python -m py_compile` both scripts.
- [ ] **Step 2:** Run every local check: `.venv/bin/python -m pytest -q`, `.venv/bin/ruff check src tests`, and in `apps/app` `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm run api:check`, `npx jest`.
- [ ] **Step 3: Commit** as "Setup: emulator test and release note".
- [ ] **Step 4 (controller, before merge):** dry-run count on production of the users the migration marks done (`select count(*) from users where setup_done_at is null` cannot run before the column exists, so count `users`), and show the owner.
