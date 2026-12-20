# Dose times while traveling, and meal check polish: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Store app doses at the right moment in any time zone, and finish the meal check's deferred items, as app 0.5.1.

**Architecture:** Doses reuse the meals' `PhoneZone` field and its conversion to the profile's clock. The meal items are small changes in `lib/foods.ts`, `reviewState.ts`, `MealFoods`, `MealActions`, `MealDayCard` and `MealsScreen`, plus server validation, docs and tests.

**Tech Stack:** Python 3.12, Flask, pydantic, pytest. Expo SDK 58, React Native, TypeScript, jest with @testing-library/react-native 14 (async `await render`, `await fireEvent`).

**Spec:** `docs/superpowers/specs/2026-12-19-travel-doses-and-meal-polish-design.md`

## Global Constraints

- This repo is public. Test data is made up. No names, health values, hostnames or account IDs.
- UI and docs text: no colons or double hyphens used as dashes. Use a comma or a new sentence.
- New UI strings, verbatim: "This meal is full. Use Edit to change it."
- Existing string reused verbatim: "Every food is removed. Undo one, or change the words and update the estimate."
- After any API change: `.venv/bin/healthsync openapi`, then in `apps/app` `npm run api:types`. Commit `apps/api/openapi.json` and `src/api/schema.ts`.
- Server checks: `.venv/bin/python -m pytest -q` (about 160 s) and `.venv/bin/ruff check src tests`. App checks in `apps/app`: `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm run api:check`, `npx jest`.
- Set `export PATH=$HOME/.local/bin:/home/linuxbrew/.linuxbrew/bin:$PATH` first.
- Commits end with the trailers:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_014nacBmyvH6LS9wZt8Dgvbh`. Author is the repo's configured git user.
- A dose or meal sent without `timezone` is stored exactly as before.

## Review Focus

1. A dose sent with `when` that already carries an offset, plus `timezone`: the offset wins, as for meals (`_on_phone_clock` only sets a zone on naive times).
2. A dose from a phone a day ahead (Asia/Tokyo vs profile America/New_York) near midnight: stored on the profile's previous day, at the same moment.
3. An unknown zone name ("Mars/Base"): 400, same message as meals.
4. "2 x 8 oz" pressed − at "1 x 8 oz": clamps per the existing ½ rule ("½ x 8 oz"), never 0.
5. A meal edit open in the Every meal list, then Edit pressed on the day card: the list's edit closes without saving.

---

### Task 1: Doses take the phone's time zone

**Files:**
- Modify: `src/healthsync/web/api.py` (`DoseIn`, `log_dose`)
- Test: `tests/test_api.py`
- Regenerate: `apps/api/openapi.json`, `apps/app/src/api/schema.ts`, `docs/api.md` if it documents `POST /doses` fields

**Interfaces:**
- Consumes: `PhoneZone`, `_on_phone_clock(fields: dict) -> dict` in `web/api.py`, `timefmt.tz()`.
- Produces: `DoseIn.timezone: PhoneZone` (optional string). Later tasks send it as `timezone`.

- [ ] **Step 1: Write failing tests** in `tests/test_api.py`, following the existing `test_doses_labs_and_blood_pressure` setup (profile zone set to America/New_York for the user):
  - `test_dose_on_phone_clock`: POST `/api/v1/doses` `{"drug": "Testdrug", "when": "2026-12-10T08:00", "timezone": "Asia/Tokyo"}` returns `ts == "2026-12-09T18:00"`, and GET `/doses` lists it at that time.
  - `test_dose_without_zone_unchanged`: the same body without `timezone` gives `ts == "2026-12-10T08:00"`.
  - `test_dose_unknown_zone`: `"timezone": "Mars/Base"` gives 400.
- [ ] **Step 2: Run them**, expect failures (unknown field `timezone` is a 400 under `Strict`, so the first test fails on status).
- [ ] **Step 3: Implement.** Add `timezone: PhoneZone` to `DoseIn`. In `log_dose`, apply the same conversion as meals: when a zone is given and `when` is naive, give it that zone, convert with `.astimezone(timefmt.tz())`, then drop tzinfo. Without a zone, keep `body.when.replace(tzinfo=None)`. Reuse `_on_phone_clock` on `body.model_dump()` or share a small helper; do not copy the logic twice.
- [ ] **Step 4: Regenerate** the OpenAPI document and app types. Run the three tests and `pytest -q tests/test_api.py tests/test_api_models.py`. Expect PASS.
- [ ] **Step 5: Commit** "Doses take the phone's time zone".

### Task 2: The app sends the zone with doses

**Files:**
- Modify: `apps/app/src/screens/DosesScreen.tsx` (both `api.POST('/api/v1/doses'` calls)
- Test: `apps/app/src/__tests__/DosesScreen.test.tsx`

**Interfaces:**
- Consumes: Task 1's `timezone` field; `phoneTimeZone(): string | null` from `@/lib/phoneZone`.

- [ ] **Step 1: Write failing tests.** Mock `@/lib/phoneZone` so `phoneTimeZone()` returns `"Asia/Tokyo"`. Assert the body of POST `/api/v1/doses` contains `timezone: "Asia/Tokyo"` for the form's Log button and for the quick log button on a recent dose row.
- [ ] **Step 2: Run** `npx jest DosesScreen`, expect FAIL.
- [ ] **Step 3: Implement.** Add `timezone: phoneTimeZone()` to both bodies.
- [ ] **Step 4: Run** the app checks. Expect PASS.
- [ ] **Step 5: Commit** "The app sends the phone's zone with doses".

### Task 3: Server food checks, docs and missing tests

**Files:**
- Modify: `src/healthsync/web/api.py` (`MealFoodIn.food`, `FoodName.food`), `src/healthsync/meal_estimate.py` (docstring), `docs/api.md`
- Possibly modify: `src/healthsync/meals.py` (`change_and_group` stale condition, double validation)
- Test: `tests/test_meal_foods.py`, `tests/test_meal_estimate.py`

**Interfaces:** No new names. `MealFoodIn.food` and `FoodName.food` refuse empty or whitespace-only text with 400.

- [ ] **Step 1: Write failing tests.**
  - POST `/meals` with `foods: [{"food": "  ", ...}]` gives 400. Same for `/meals/estimate` with a `FoodName` of `""`.
  - POST `/meals` with 13 foods gives 400 "Check the foods"; with `foods: []` gives 400.
  - `/meals/estimate` when the person's key is refused gives 502 with code `api_key_refused` (follow how existing tests fake the Claude client).
  - POST `/meals` with `foods` within 30 minutes of an imported Clarity meal with an overlapping description joins it: one meal, its `est_foods` are the approved foods.
  - PATCH `/meals/999999` asserts status 404 and error code `not_found` (strengthen the existing weak check).
- [ ] **Step 2: Run them**, expect the empty-name tests to fail. The others may already pass. Note which in the report.
- [ ] **Step 3: Implement.** Strip and require at least one character for both `food` fields (a pydantic validator or `constr`-style `Field` with `min_length=1` after stripping). In `meal_estimate.estimate`'s docstring and in `docs/api.md` under `/meals/estimate`, add one sentence: "When foods are given, the answer must list as many foods, or that meal gets no estimate." If `foods` is validated twice on one request, keep one check. If the `stale` condition in `change_and_group` re-tags when nothing relevant changed, narrow it to description, time or foods changing, with a test.
- [ ] **Step 4: Run** `pytest -q` and ruff. Expect PASS.
- [ ] **Step 5: Commit** "Meal foods: refuse empty names, document the count rule, cover the gaps".

### Task 4: Amounts and plurals

**Files:**
- Modify: `apps/app/src/lib/foods.ts`
- Test: `apps/app/src/__tests__/foods.test.ts`

**Interfaces:**
- Consumes and keeps: `amountNumber(amount: string): number | null`, `stepAmount(amount: string, dir: 1 | -1): string`, `scaleFood`.

- [ ] **Step 1: Write failing tests.**
  - `amountNumber("¼ cup") === 0.25`, `amountNumber("¾ cup") === 0.75`, `amountNumber("1 ⅓ cups")` is about 1.333, `amountNumber("2 x 8 oz") === 2`.
  - `stepAmount("2 x 8 oz", 1) === "3 x 8 oz"`, `stepAmount("1 x 8 oz", -1) === "½ x 8 oz"`.
  - `stepAmount("1 shoe", 1) === "2 shoes"` and back down to `"1 shoe"` (not "sho").
  - `stepAmount("1 loaf", 1) === "2 loaves"`, back to `"1 loaf"`. `stepAmount("1 half", 1) === "2 halves"`, back to `"1 half"`.
  - Existing cases still pass.
- [ ] **Step 2: Run** `npx jest foods`, expect FAIL.
- [ ] **Step 3: Implement.** Read ¼ ½ ¾ ⅓ ⅔ as numbers, alone or after a whole number. Treat "N x rest" as a count N of "rest", where only N steps and "rest" is never pluralized. Add f to ves for loaf and half (a short word list, not a general rule) and its reverse; plural "shoe" is "shoes" and its singular is "shoe".
- [ ] **Step 4: Run** the app checks. Expect PASS.
- [ ] **Step 5: Commit** "Amounts: fractions, counts with x, and a few plurals".

### Task 5: Food rows and the blocked check

**Files:**
- Modify: `apps/app/src/components/meals/MealFoods.tsx`, `apps/app/src/components/meals/reviewState.ts`
- Test: `apps/app/src/__tests__/MealFoods.test.tsx`, `apps/app/src/__tests__/reviewState.test.ts`, `apps/app/src/__tests__/MealReview.test.tsx`

**Interfaces:**
- Keeps: `isBlocked(i: Item): boolean`, `isStale(i: Item)`.

- [ ] **Step 1: Write failing tests.**
  - `reviewState`: an item with every row removed and only `carbs` changed is blocked. With the words changed it is not.
  - `MealReview`: remove every food, change carbs, and the screen shows "Every food is removed. Undo one, or change the words and update the estimate." with no Save or Update estimate button.
  - `MealFoods`: tapping "Undo removing X" brings the row back. Pressing "More X" on a typed amount steps the typed number and keeps the row not priced.
  - `MealFoods`: the ✕, − and + buttons have `width` and `height` 44 in their style. The amount input has a fixed `width`.
- [ ] **Step 2: Run**, expect FAIL.
- [ ] **Step 3: Implement.** `isBlocked` ignores a carbs-only change: blocked when not pricing, every row removed, rows exist, and the words have not moved. Buttons 44 by 44 (drop hitSlop if no longer needed). Fixed amount width that fits "12 slices" at the body font. Check the removed-row highlight against the theme's text colour in light and dark; if it is below 3:1 for the band or 4.5:1 for its text, use the theme's existing stronger band step.
- [ ] **Step 4: Run** the app checks. Expect PASS.
- [ ] **Step 5: Commit** "Food rows: 44 px buttons, steady amount width; all removed stays blocked".

### Task 6: Day card, one edit at a time, full meals

**Files:**
- Modify: `apps/app/src/components/meals/MealActions.tsx`, `apps/app/src/components/meals/MealDayCard.tsx`, `apps/app/src/screens/MealsScreen.tsx`
- Test: `apps/app/src/__tests__/MealDayCard.test.tsx`, `apps/app/src/__tests__/MealsScreen.test.tsx`

**Interfaces:**
- Consumes: `MealPatch` from `@/api/types`.
- Produces: `MealsScreen` owns one `editing` state, `{ where: 'card' | 'list'; id: number } | null`, passed to `MealDayCard` as `editing` and `onEdit(id: number | null)`. Opening an edit in one place sets it, which closes the other.

- [ ] **Step 1: Write failing tests.**
  - `MealDayCard`: with Add open, Edit, Redo estimate and Delete are still on screen.
  - `MealDayCard`: a meal whose description is at `MAX_DESCRIPTION - 2` characters or longer shows "This meal is full. Use Edit to change it." after Add, and no text field.
  - `MealDayCard`: the Add save sends `timezone: null` in the PATCH body.
  - `MealsScreen`: open Change on a meal in the Every meal list, then Edit on the day card. The list's check is gone and one check is on screen.
- [ ] **Step 2: Run**, expect FAIL.
- [ ] **Step 3: Implement.** Keep the action row rendered while Add is open. Lift edit state into `MealsScreen` as above. Show the full-meal sentence when `MAX_DESCRIPTION - meal.description.length - 2 < 1`. Type change callbacks with `MealPatch` and remove the `as MealIn` cast.
- [ ] **Step 4: Run** the app checks. Expect PASS.
- [ ] **Step 5: Commit** "Day card: actions stay while adding, one edit at a time, full meals".

### Task 7: Emulator wait and version 0.5.1

**Files:**
- Modify: `apps/app/scripts/android-e2e/phone.py` (`scroll_to`), `apps/app/scripts/android-e2e/signed_in_test.py` if a step needs it, `apps/app/app.config.ts`, `apps/app/src/__tests__/healthService.test.ts` (version string)
- Create: `apps/app/store/release-notes/0.5.1.txt`

- [ ] **Step 1:** In `scroll_to`, when the screen did not change after a swipe and any node says "Estimating calories", wait up to 30 seconds for it to go away and try again, instead of failing. Keep the 40-swipe cap.
- [ ] **Step 2:** If the emulator test logs a dose, send nothing new; the app sends the zone itself. If a step asserts a dose's stored time, confirm it still holds with the emulator in its default zone.
- [ ] **Step 3:** Set the version to `0.5.1` in `app.config.ts` and in `healthService.test.ts`.
- [ ] **Step 4:** Write `release-notes/0.5.1.txt`, under 500 characters, no colons used as dashes:
  "Doses logged while traveling are saved at the right time. Meal check buttons are bigger, amounts like ¼ cup and 2 x 8 oz step correctly, and only one meal edit is open at a time."
- [ ] **Step 5:** Run `python -m py_compile` on the two scripts and the app checks. Commit "0.5.1: dose times while traveling, meal check polish".
