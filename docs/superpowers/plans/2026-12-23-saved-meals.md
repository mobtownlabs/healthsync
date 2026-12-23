# Saved Meals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Offer meals the person logged and approved before as a list grouped by meal time, so logging one again takes a tap and a Save and makes no Claude call when nothing changes.

**Architecture:** The list is computed on each request from `health_events` (logged meals with approved `est_foods`), with a small `hidden_meals` table for "Don't suggest". Logging again goes through the existing `meals.log_and_group` with the foods and a new `from_meal`, whose food tags are copied so neither the nutrition estimate nor the grouping calls Claude. The app opens its existing check (`MealReview`) already priced; the website logs again from a small form.

**Tech Stack:** Python 3.12, Flask, SQLAlchemy, Alembic, pydantic (server); Expo, React Native, TypeScript, Jest (app).

**Spec:** `docs/superpowers/specs/2026-12-23-saved-meals-design.md`

## Global Constraints

- The list holds meals with source in `db.dedupe.LOGGED_MEAL_SOURCES` (web, app, mcp), logged in the last 90 days, with non-empty `est_foods`. One-off meals are included.
- Same meal = the same foods with the same amounts, compared after trimming and lower-casing.
- Meal time from the local clock time of a log: breakfast before 10:30, lunch 10:30 to before 14:30, dinner 17:00 to before 21:30, snack otherwise. An entry's group is the one most of its logs fall in; a tie goes to the latest log's group.
- An unchanged re-log makes no Claude call (nutrition or grouping). Changing amounts or removing foods makes none. Only added foods are estimated.
- Hidden entries stay hidden after new logs of them, and can be shown again.
- Duplicate rules are unchanged (a logged meal within 2 minutes is a duplicate).
- `hidden_meals` uses `UserOwned`; its unique constraint starts with `user_id`.
- Endpoints are named `/meals/saved` (not "suggestions": `MealSuggestion` is the photo feature's model).
- After the API change run `healthsync openapi`, commit `apps/api/openapi.json`, then `npm run api:types` in `apps/app`.
- UI text: no colons or double hyphens as dashes. Every UI change is checked in dark mode by screenshot.

## Review Focus

1. `from_meal` naming another person's meal: nothing of theirs is copied or revealed; the meal logs as if `from_meal` were absent (test in Task 2).
2. A double tap on Save: the second is a duplicate and adds nothing (test in Task 2).
3. Amounts changed in the check: tags are still copied (same foods), and no call is made; a food added: tags are not copied and grouping runs for it (tests in Task 2).
4. The source meal deleted between opening the list and saving: the meal still logs with the foods sent (test in Task 2).
5. A hidden meal logged again stays out of the list, and the hidden list lets it back (test in Task 1).

---

### Task 1: The saved meals list and hiding (server)

**Files:**
- Modify: `src/healthsync/db/models.py` (add `HiddenMeal`)
- Create: `src/healthsync/db/migrations/versions/0018_hidden_meals.py`
- Create: `src/healthsync/saved_meals.py`
- Test: `tests/test_saved_meals.py`

**Interfaces:**
- Produces:
  - `HiddenMeal(UserOwned, Base)`, table `hidden_meals`: `id` int pk, `meal_key` String(64) not null, `created_at` DateTime; `UniqueConstraint("user_id", "meal_key")`.
  - `saved_meals.meal_key(foods: list[dict]) -> str`: sha256 hex of the JSON of the sorted list of `[food.strip().lower(), (amount or "").strip().lower()]`.
  - `saved_meals.meal_time(ts: datetime) -> Literal["breakfast", "lunch", "snack", "dinner"]`.
  - `saved_meals.saved(session, now: datetime) -> dict` returning `{"group_now": <meal_time(now)>, "meals": [Entry...], "hidden": [Entry...]}` where `Entry = {"key": str, "meal_id": int, "description": str, "foods": list[dict], "kcal": float | None, "count": int, "last_logged": "YYYY-MM-DDTHH:MM", "group": str}`. `meal_id`, `description`, `foods`, `kcal` come from the latest log. `meals` excludes hidden keys and is sorted by count descending, then `last_logged` descending, at most 20 per group. `hidden` holds hidden entries that still have a log in the window, latest first.
  - `saved_meals.hide(session, key: str) -> None` (idempotent) and `saved_meals.unhide(session, key: str) -> None` (idempotent).

- [ ] **Step 1: Write the failing tests** in `tests/test_saved_meals.py` with the `db` fixture and made-up meals (store them with `meals.store(..., foods=[...])`):
  - `test_meal_time_boundaries`: 10:29 breakfast, 10:30 lunch, 14:29 lunch, 14:30 snack, 17:00 dinner, 21:29 dinner, 21:30 snack, 03:00 breakfast.
  - `test_same_foods_make_one_entry_with_a_count`: three logs of the yogurt bowl (foods differ only in case and spaces) at 07:30 on three days, one oatmeal log; `meals` has the bowl first with `count == 3` and `group == "breakfast"`, oatmeal `count == 1`.
  - `test_changed_amounts_are_another_entry`.
  - `test_left_out`: a meal 91 days old, a Clarity meal (`source="clarity"`) with `est_foods`, and a logged meal with no foods are all absent.
  - `test_group_is_the_most_common_time`: two logs at 08:00 and one at 15:00 give breakfast; one at 08:00 and one at 15:00 (tie) give the latest's group.
  - `test_hide_and_unhide`: after `hide(key)` the entry is in `hidden`, not `meals`; a new log of it keeps it hidden; `unhide(key)` brings it back; hiding twice is fine.
  - `test_other_users_meals_never_show`: a second user's meals are absent (use `tenancy.as_user`).
- [ ] **Step 2: Run** `pytest tests/test_saved_meals.py -q`. Expected: FAIL, `saved_meals` does not exist.
- [ ] **Step 3: Add the model and migration 0018** (down_revision `0017`), then **implement `saved_meals.py`**. Read meals with `HealthEvent.kind == "meal"`, `source.in_(dedupe.LOGGED_MEAL_SOURCES)`, `ts >= now - 90 days`, `est_foods` not null, newest first, and group them in Python by `meal_key`.
- [ ] **Step 4: Run** `pytest tests/test_saved_meals.py tests/test_migrations.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** "Saved meals: the list of meals logged before, and hiding".

### Task 2: Logging again without Claude (server)

**Files:**
- Modify: `src/healthsync/meals.py` (`store`, `log_and_group`)
- Test: `tests/test_saved_meals.py`

**Interfaces:**
- Consumes: `saved_meals.meal_key`.
- Produces: `meals.store(..., foods=None, from_meal: int | None = None)` and `meals.log_and_group(..., foods=None, from_meal: int | None = None)`. With `from_meal` naming one of the current user's logged meals that has `food_tags`, and `foods` whose food names (trimmed, lower-cased, as a set) equal that meal's, the new meal gets a copy of its `food_tags`. A `from_meal` that is missing, another user's, or has different foods is ignored. `foods` are required for the copy; `from_meal` never supplies foods by itself.

- [ ] **Step 1: Write the failing tests**, with `meal_tags.api_key_for_current_user` patched to return a key and `anthropic.Anthropic` patched to a stub that fails the test if any request is made:
  - `test_relog_unchanged_makes_no_claude_call`: log the bowl with foods, set its `food_tags`; `log_and_group(description, None, None, "app", foods=same, from_meal=id)` logs, copies `food_tags` and `est_kcal`, and the stub is never called.
  - `test_relog_with_changed_amounts_copies_tags`: same foods, other amounts and numbers; tags copied, no call.
  - `test_relog_with_an_added_food_groups_it`: a banana added; `food_tags` is None after `store` (grouping is left to run).
  - `test_from_meal_of_another_user_is_ignored`: tags not copied, the meal logs.
  - `test_from_meal_deleted_still_logs`.
  - `test_double_tap_is_a_duplicate`: the same re-log twice within 2 minutes returns `duplicate`.
- [ ] **Step 2: Run** `pytest tests/test_saved_meals.py -q`. Expected: the new tests FAIL (unexpected keyword `from_meal`).
- [ ] **Step 3: Implement** in `store` (after the foods are set, for "logged" and "joined"), passing `from_meal` through `log_and_group`.
- [ ] **Step 4: Run** `pytest tests/test_saved_meals.py tests/test_meals.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** "Log a meal again from an earlier one, with its food tags".

### Task 3: API

**Files:**
- Modify: `src/healthsync/web/api.py`, `src/healthsync/web/api_models.py` if the models live there, `docs/api.md`, `apps/api/openapi.json`, `apps/app/src/api/schema.ts`, `apps/app/src/api/types.ts` (export the new types)
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: Task 1 and Task 2.
- Produces:
  - `GET /api/v1/meals/saved` (query `timezone: PhoneZone`, so "now" and meal times use the phone's clock as `POST /meals` does) returns `SavedMeals {group_now, meals: list[SavedMeal], hidden: list[SavedMeal]}`; `SavedMeal` mirrors the Entry fields, `foods` as `list[MealFood]`.
  - `POST /api/v1/meals/saved/hide` and `POST /api/v1/meals/saved/unhide`, body `SavedMealKey {key: str (64 hex)}`, response `SavedMeals` (the list after the change).
  - `MealIn.from_meal: int | None` ("An earlier meal this one repeats. Its food tags are reused when the foods are the same").
  - App types `SavedMeals`, `SavedMeal`.

- [ ] **Step 1: Write the failing tests** in `tests/test_api.py`: the list for the token's user; hide then unhide round trip; a key that is not 64 hex characters is 400; `POST /meals` with `from_meal` copies tags; another user's token never sees the first user's saved meals.
- [ ] **Step 2: Run** `pytest tests/test_api.py -q -k saved`. Expected: FAIL with 404.
- [ ] **Step 3: Implement** the endpoints with `@endpoint`, tag "Meals"; document them in `docs/api.md`; run `healthsync openapi`, then `npm run api:types` in `apps/app`.
- [ ] **Step 4: Run** `pytest tests/test_api.py tests/test_api_models.py -q` and `npm run api:check` in `apps/app`. Expected: PASS.
- [ ] **Step 5: Commit** "API for saved meals".

### Task 4: App

**Files:**
- Create: `apps/app/src/components/meals/SavedMeals.tsx`
- Modify: `apps/app/src/components/meals/MealForm.tsx`, `reviewState.ts` (Draft `fromMeal?: number`, sent as `from_meal`), `apps/app/src/screens/MealsScreen.tsx` (fetching and hiding)
- Test: `apps/app/src/__tests__/SavedMeals.test.tsx`, existing MealForm or MealsScreen tests

**Interfaces:**
- Consumes: `GET /meals/saved`, `POST /meals/saved/hide|unhide`, `MealIn.from_meal`.
- Produces: `SavedMeals({ saved, onPick, onHide, onUnhide })`. `MealForm` gains an optional `saved` prop and `onHide`, `onUnhide`.

Copy (exact): heading "Your breakfasts" / "Your lunches" / "Your snacks" / "Your dinners" for `group_now`; the link "Show lunches, snacks, dinners" names the other three in that order; each row shows the description and "· N×" when N > 1; the hide action is "Don't suggest"; the hidden list is "Hidden meals" with "Suggest again". No list when `meals` and `hidden` are both empty.

- [ ] **Step 1: Write the failing tests**: the list opens on `group_now`, the others appear after the link; tapping a row opens the check (`MealReview`) with the time now, the foods priced and no estimate request; Save sends `from_meal` and the foods; "Don't suggest" calls hide and the row moves to "Hidden meals"; "Suggest again" calls unhide.
- [ ] **Step 2: Run** `npx jest src/__tests__/SavedMeals.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.** The row opens `setFound([{ description, when: localNowIso(), sure: true, carbs: '', foods, fromMeal: meal_id }])`. Rows are buttons with accessible labels; touch targets at least 44 points; colours from the theme only.
- [ ] **Step 4: Run** the app checks: `npm run typecheck && npm run lint && npm run format:check && npm test`. Expected: all pass.
- [ ] **Step 5: Commit** "App: log a meal you had before from the meal form".

### Task 5: Website

**Files:**
- Modify: `src/healthsync/web/app.py` (Meals page and routes), its page styles (light and dark)
- Test: `tests/test_web.py` (or the file that tests the Meals page)

**Interfaces:**
- Consumes: `saved_meals.saved`, `hide`, `unhide`, `meals.log_and_group(..., foods=, from_meal=)`.
- Produces: on the Meals page above the log form, the same headings and copy as Task 4. Each row is a small form: the time (default now, editable) and "Log again", which posts to `POST /meals/again/<meal_id>`. The server reads that meal's foods, then logs with `foods` and `from_meal` and redirects to the page. "Don't suggest" posts `POST /meals/saved/hide`, and "Suggest again" posts `POST /meals/saved/unhide`. CSRF on every POST.

- [ ] **Step 1: Write the failing tests**: the list renders for the signed-in user only; "Log again" logs a meal with the source meal's foods and makes no Claude call (same stub as Task 2); another user's meal id is 404; hide and unhide work; a POST without CSRF is refused.
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement**, with descriptions escaped.
- [ ] **Step 4: Run** `pytest -q` and `ruff check src tests`. Expected: PASS.
- [ ] **Step 5: Commit** "Website: log a meal you had before".

### Task 6: Docs and the dark mode check

**Files:**
- Modify: `CLAUDE.md` (a line for `saved_meals.py` and `hidden_meals`), `src/healthsync/sql_sandbox.py` only if new tables need listing there for `run_sql` (hidden_meals may be readable as the person's own data; follow how other user tables are exposed)

- [ ] **Step 1:** Add the docs line. Check `run_sql`'s per-user views cover or deliberately skip `hidden_meals`, and record which in the commit message.
- [ ] **Step 2:** With `apps/app/scripts/android-e2e/server.py` (made-up data with logged meals that have foods), a web export of the app, and Playwright with `color_scheme` dark and light, screenshot the meal form with the list, the check opened from a row, and the website's Meals page. Look at them, and fix contrast or layout problems before going on.
- [ ] **Step 3: Run** the whole suite: `pytest -q`, and in `apps/app` the checks from Task 4 plus `npx expo export --platform web`. Expected: all pass.
- [ ] **Step 4: Commit** "Docs for saved meals".
