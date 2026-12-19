# Meal Check and Edit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every meal logged in the app is checked with its foods and calories before saving. The
numbers approved are stored. Meals can be edited, added to or re-estimated from the day card.

**Architecture:** A new `POST /api/v1/meals/estimate` prices meals without saving them, using the
existing nutrition prompt. `POST /meals` and `PATCH /meals/{id}` accept an approved `foods` list and
store it as the estimate. In the app, a pure `lib/foods.ts` does amount stepping and sums. A
`MealFoods` component shows the editable food rows, and `MealReview` becomes the one check for new,
edited, added-to and redone meals.

**Tech Stack:** Python 3.12, Flask, pydantic, SQLAlchemy, pytest. Expo SDK 58, React Native,
TypeScript, jest and @testing-library/react-native.

**Spec:** `docs/superpowers/specs/2026-12-19-meal-check-and-edit-design.md`, with mockups in
`docs/superpowers/specs/2026-12-19-meal-check-mockups.png`.

## Global Constraints

- The repo is public. Tests and fixtures use made-up meals only.
- Claude is called only with the person's own key, through `meal_ai.ask`. Log lines name only the
  error type, never meal text.
- The estimate uses `meal_tags.NUTRITION_SYSTEM` unchanged, and food lists are checked with the same
  rules as `meal_tags._foods` and `_LIMITS`. The emulator's fake Claude (`apps/app/scripts/android-e2e/server.py`)
  tells calls apart by system prompt, so the system prompt must stay the same.
- At most 12 foods per meal. Food names at most 100 characters, amounts at most 60.
- New meals send `timezone: phoneTimeZone()`. Edits send `timezone: null`.
- UI copy is exactly as in the spec, with no colons or double hyphens used as dashes in prose. The
  title "Step 2 of 2: check and save" is kept as approved.
  - Buttons: "Read meal", "✓ Save meal" / "✓ Save N meals", "Update estimate", "Back", "Edit",
    "Add to this meal", "Redo estimate", "Delete".
  - Other text: "What else did you have?", "<Food> removed" with "Undo", "not priced".
- After any API change: `.venv/bin/healthsync openapi`, then `cd apps/app && npm run api:types`.
  Commit both. `src/api/types.ts` overrides fields that have defaults so they are optional, as is
  done for `MealIn`.
- Server tests: `.venv/bin/python -m pytest -q`, which takes about 155 s, so allow 180 s. App checks
  in `apps/app`: `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm run api:check`,
  `npx jest`.
- Commits end with the two attribution lines:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_014nacBmyvH6LS9wZt8Dgvbh`
- App version 0.5.0, in `apps/app/app.config.ts` and asserted in
  `apps/app/src/__tests__/healthService.test.ts`.

## Review Focus

1. **The estimate fails** (no key 400, daily limit 429, Claude 502 or 504). The check still opens
   with the meal, says why there are no numbers, and offers "✓ Save meal", which sends no `foods`.
   Pinned in Task 5.
2. **Amounts that are not whole numbers**, such as "½ cup", "1.5 cups", "0.5 oz", "1/2 cup" and
   "a handful". Stepping must never produce NaN or "0 cup", and text-only amounts get no −/+.
   Pinned in Task 3.
3. **A food list from a client that breaks the rules**: 13 foods, a negative number, or sums over
   `_LIMITS`. The answer is 400 with a sentence, and nothing is stored or changed. Pinned in Task 2.
4. **An older meal with no saved foods.**
   - Edit shows no food rows and offers "Update estimate".
   - Add to this meal estimates the old and new words together.
   - Redo shows "Was" only when there was a total.

   Pinned in Task 7.
5. **Two meals in one check, and the second is refused.** The first stays saved and leaves the
   check. The second stays with the server's sentence. Pinned in Task 5.

---

### Task 1: Estimate meals without saving them

**Files:**
- Create: `src/healthsync/meal_estimate.py`
- Modify: `src/healthsync/meal_tags.py` (expose a checker), `src/healthsync/web/api.py`, `docs/api.md`, `apps/api/openapi.json`
- Test: `tests/test_meal_estimate.py`

**Interfaces:**
- Produces:
  - `meal_tags.check_foods(listed: object) -> list[dict] | None`. This is today's `_foods`
    renamed, with `_foods` kept as an alias. It also returns None for more than 12 foods.
  - `meal_estimate.estimate(meals: list[dict]) -> list[list[dict] | None]`. Input items are
    `{"description": str, "carbs_g": float | None, "foods": [{"food", "amount"}] | None}`. The
    output is in the same order, with None for a meal Claude gave no valid foods for. It raises
    `MealHelpError`.
  - `POST /api/v1/meals/estimate`.
    - Body `MealEstimateIn {meals: list[EstimateItem]}`, with 1 to `meal_text.MAX_MEALS` (10)
      meals. `EstimateItem {description: str (max 500), carbs_g: float | None (0 to 500),
      foods: list[FoodName] | None (max 12)}`, and `FoodName {food: str (max 100), amount: str
      (max 60)}`.
    - Response `MealsEstimated {meals: list[MealEstimated]}`. `MealEstimated {foods:
      list[MealFood], totals: MealTotals | None}`, where `foods` is empty and `totals` null when
      no estimate was given. `MealTotals {kcal, carbs_g, protein_g, fat_g, fiber_g}` is the sum of
      the foods, rounded to 0.1.
    - Errors 400, 429, 502 and 504, as read-text gives them.

- [ ] **Step 1: Write the failing tests** in `tests/test_meal_estimate.py`. Use a fake Anthropic
  client, as `tests/test_meal_text.py` does with its `claude` fixture. Write these tests:
  - `test_two_meals_are_priced_in_one_call_and_nothing_is_stored`: posts two meals and asserts:
    - one call to Claude
    - the response's foods and totals (totals equal the sums)
    - `health_events` unchanged
    - the logs contain no meal text
  - `test_given_foods_are_priced_as_given`: posts `foods: [{"food": "Toast", "amount": "2 slices"}]`,
    and asserts the prompt line holds "Toast, 2 slices" and the words "exactly these foods".
  - `test_logged_carbs_are_a_hint`: asserts the prompt line ends with "(logged carbs 40 g)".
  - `test_a_bad_answer_gives_no_estimate_for_that_meal`: Claude returns a negative kcal for meal 2.
    Meal 1 is priced, and meal 2 has `foods == []` and `totals is None`.
  - `test_no_key_is_400_and_the_daily_limit_is_429`.
  - `test_more_than_ten_meals_or_twelve_foods_is_400`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_meal_estimate.py -q`.
  Expected: it fails, because the endpoint and module don't exist yet.

- [ ] **Step 3: Implement.**
  - `meal_estimate.py` defines `TASK = Task(name="meal estimate", doing="Estimating calories", could_not="Claude could not estimate this meal now.", otherwise="save it without an estimate", failed_code="estimate_failed", timeout_s=25)`
    and `estimate_throttle = LoginThrottle(per_email=200, window=86400)`.
  - Build prompt lines as `"{i}: {description}{hint}{foods}"`, where `i` is the list index, `hint`
    is the same text as `_nutrition_line`, and `foods` is
    `". Use exactly these foods and amounts, priced as given: Toast, 2 slices; Latte, 12 oz"`.
    Prefix them with the same "Meals, one per line as id: description:" header.
  - Make one `ask(TASK, estimate_throttle, meal_tags.NUTRITION_SYSTEM, meal_tags.NUTRITION_SCHEMA, prompt)`
    call, and map the answers back by id through `check_foods`.
  - The endpoint goes next to `read_meal_text` in `api.py`. Its docstring says it stores nothing.
  - Document the endpoint in `docs/api.md`.
  - Run `healthsync openapi` and `npm run api:types`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_meal_estimate.py tests/test_api.py -q`.
  Expected: it passes, including the openapi match.

- [ ] **Step 5: Commit** with the message "Estimate meals without saving them".

### Task 2: Save the approved foods with a meal

**Files:**
- Modify: `src/healthsync/meals.py` (`store`, `change`, `log_and_group`, `change_and_group`),
  `src/healthsync/web/api.py` (`MealIn`, `MealPatch`), `docs/api.md`, `apps/api/openapi.json`,
  `apps/app/src/api/schema.ts`, `apps/app/src/api/types.ts`
- Test: `tests/test_meals.py` (or the existing meal tests file), `tests/test_api.py`

**Interfaces:**
- Consumes: `meal_tags.check_foods`.
- Produces:
  - `MealIn.foods` and `MealPatch.foods: list[MealFoodIn] | None = None`. `MealFoodIn` has the
    same fields as `MealFood`, Strict, with name max 100, amount max 60, and numbers ≥ 0.
  - `meals.log_and_group(..., foods: list[dict] | None = None)` and
    `meals.change_and_group(meal_id, **fields)`, where `fields` may hold `foods`.
  - `meals.set_foods(meal, foods) -> None` stores `est_foods` and the `est_` sums, or raises
    `MealError("Check the foods. ...")` when `check_foods` returns None.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_meal_saved_with_foods_keeps_them_and_asks_claude_nothing`: POST with two foods. Assert
    the `est_` sums equal the foods, `est_foods` is the list given, no nutrition call was made (the
    fake client counts calls by system prompt), and food tags are still requested.
  - `test_patch_with_only_foods_replaces_the_estimate`: an unchanged description plus new foods.
    Assert the estimate is replaced. On a meal joined to Clarity, assert the `Join` has `edited` set.
  - `test_patch_with_new_words_and_no_foods_estimates_again`: today's behaviour is kept.
  - `test_bad_foods_are_refused_and_nothing_changes`: parametrize over 13 foods, kcal -1, and five
    foods of 1000 kcal (over the 4000 limit). Assert a 400 with `error.message` starting
    "Check the foods", and that the row is unchanged or not created.
  - `test_foods_on_another_users_meal_is_404`.

- [ ] **Step 2: Run** the new tests. Expected: they fail.

- [ ] **Step 3: Implement.**
  - `store` and `change` take `foods: list[dict] | None`.
  - `change` treats a `foods` key as a change even when the words, time and carbs are the same. It
    applies `set_foods` after `_forget_estimates`, and sets the `edited` flag on a join.
  - `log_and_group` and `change_and_group` run `_group()` as now. Because `est_kcal` is already set,
    only the tags are worked out.
  - `api.py` passes `foods` through. A `MealError` becomes a 400, as now.
  - Update `docs/api.md`, then regenerate openapi and the types. In `types.ts`, make `foods`
    optional on `MealIn` and `MealPatch`.

- [ ] **Step 4: Run** the full server suite: `.venv/bin/python -m pytest -q` (allow 180 s).
  Expected: all pass.

- [ ] **Step 5: Commit** with the message "Save the approved foods with a meal".

### Task 3: Food amounts and totals in the app

**Files:**
- Create: `apps/app/src/lib/foods.ts`
- Test: `apps/app/src/__tests__/foods.test.ts`

**Interfaces:**
- Produces, with `Food` as the API's `MealFood`:
  - `type Totals = { kcal: number; carbs_g: number; protein_g: number; fat_g: number; fiber_g: number }`
  - `totals(foods: Food[]): Totals`, the sums rounded to 0.1.
  - `amountNumber(amount: string): number | null`, the leading number. It reads "2", "1.5", "½",
    "1/2" and "1 1/2", and gives null for "a handful".
  - `stepAmount(amount: string, dir: 1 | -1): string | null`. This gives the new amount, or null
    when it cannot step (no number, or already at ½ going down). The step is 1 above 1, and ½ at 1
    and below.
  - `scaleFood(food: Food, amount: string): Food`, which scales every nutrient by new ÷ old number.

- [ ] **Step 1: Write the failing tests** with exact cases:
  - `stepAmount('1 slice', 1) === '2 slices'`
  - `stepAmount('2 slices', -1) === '1 slice'`
  - `stepAmount('1 slice', -1) === '½ slice'`
  - `stepAmount('½ cup', -1) === null`
  - `stepAmount('½ cup', 1) === '1 cup'`
  - `stepAmount('1 tbsp', 1) === '2 tbsp'`
  - `stepAmount('12 oz', 1) === '13 oz'`
  - `stepAmount('1.5 cups', 1) === '2.5 cups'`
  - `stepAmount('1/2 cup', 1) === '1 cup'`
  - `stepAmount('2 large', 1) === '3 large'`
  - `stepAmount('a handful', 1) === null`
  - `scaleFood({..., amount: '1 slice', kcal: 160, carbs_g: 33}, '2 slices')` gives kcal 320 and
    carbs 66.
  - `totals` over two foods equals the sums.
  - No result is ever NaN.

- [ ] **Step 2: Run** `npx jest foods`. Expected: it fails, because the module is missing.

- [ ] **Step 3: Implement.**
  - Plurals: add "s" when going from 1 or ½ to more than 1, and drop it going back to 1 or ½. Only
    do this when the unit is a plain word that is not in `NO_PLURAL = ['oz', 'g', 'ml', 'tbsp', 'tsp', 'lb', 'large', 'medium', 'small']`
    and doesn't already end in "s".
  - Write ½ as "½". Write other fractions as decimals with at most one place.

- [ ] **Step 4: Run** `npx jest foods && npm run typecheck`. Expected: it passes.

- [ ] **Step 5: Commit** with the message "Food amounts and totals in the app".

### Task 4: Editable food rows

**Files:**
- Create: `apps/app/src/components/meals/MealFoods.tsx`
- Test: `apps/app/src/__tests__/MealFoods.test.tsx`

**Interfaces:**
- Consumes: `lib/foods.ts`.
- Produces: `MealFoods` with these props:
  - `foods: FoodRow[]`, where `type FoodRow = Food & { key: number; removed: boolean; priced: boolean }`
  - `onChange: (next: FoodRow[]) => void`
  - `disabled?: boolean`

  It also renders the totals line `Meal total` with the text `nutritionLine(totals(priced and not removed))`.

- [ ] **Step 1: Write the failing tests.**
  - `a row shows its name, calories, protein and carbs`: expects "Sourdough toast", "160 cal" and
    "5 g protein · 33 g carbs".
  - `✕ removes a food and Undo brings it back`: press the button labelled "Remove Butter". Expect
    "Butter removed", the total drops by its kcal, and pressing "Undo" restores it.
  - `+ doubles a slice of toast at once`: press "More Sourdough toast". Expect "2 slices" and
    "320 cal", and `priced` stays true.
  - `typing an amount marks the food not priced`: change the amount field, labelled "Amount of
    Latte", to "16 oz, oat milk". Expect "not priced", and `onChange` is called with that row
    `priced: false`.
  - `a text amount has no − or +`: a row with amount "a handful" has no "More …" button.

- [ ] **Step 2: Run** `npx jest MealFoods`. Expected: it fails.

- [ ] **Step 3: Implement** to match mockup panels 1 to 3.
  - The top line is name, calories and ✕. The second line is protein and carbs, then − amount +.
  - Accessibility labels are "Remove <food>", "Less <food>", "More <food>" and "Amount of <food>".
  - Use theme tokens, not hex values.

- [ ] **Step 4: Run** `npx jest MealFoods && npm run typecheck && npm run lint`. Expected: it passes.

- [ ] **Step 5: Commit** with the message "Editable food rows for the meal check".

### Task 5: The check prices meals and saves what it showed

**Files:**
- Modify: `apps/app/src/components/meals/MealReview.tsx`
- Test: `apps/app/src/__tests__/MealReview.test.tsx` (create if absent, otherwise extend)

**Interfaces:**
- Consumes: `MealFoods`, `lib/foods.ts`, the API types `MealEstimateIn` and `MealsEstimated` from
  Task 1.
- Produces: `MealReview` with these props:
  - `meals: Draft[]`, where
    `type Draft = { description: string; when: string; sure: boolean; carbs: string; foods: Food[] | null; was?: Totals | null }`.
    `foods: null` means price it on open.
  - `estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>`
  - `onSave: (bodies: MealIn[], saved: () => void) => Promise<void>`. Every body carries `foods`
    when the check has a current estimate, and leaves it out when it has none.
  - `onBack: () => void`
  - `title?: string`, defaulting to "Step 2 of 2: check and save".

- [ ] **Step 1: Write the failing tests.**
  - `opens, prices every meal in one call, and shows foods and totals`: one call to `estimate`, and
    "Meal total" is shown.
  - `saves exactly the foods shown`: press ✕ on one food and + on another, then "✓ Save meal".
    `onSave` gets `foods` without the removed food and with the scaled one.
  - `changed words turn Save into Update estimate, which prices the new words and drops food edits`:
    assert the second `estimate` call has no `foods` and the line "Your food changes were replaced
    by the new estimate." is shown.
  - `a typed amount turns Save into Update estimate, which prices the edited foods`: assert the call
    has `foods` with names and amounts.
  - `when the estimate fails, the check says why and saves without foods`: `estimate` rejects with
    ApiError 502 "Claude could not estimate this meal now." The message is shown with " It will be
    estimated after saving.", "✓ Save meal" is present, and the body has no `foods`.
  - `two meals, the second refused, keeps the first saved and the second in the check`.
  - `Redo shows Was next to the new total` when `was` is set.

- [ ] **Step 2: Run** `npx jest MealReview`. Expected: it fails.

- [ ] **Step 3: Implement.**
  - State per meal: rows, the last priced words, the carbs, and whether the estimate is current.
  - The main button is "Update estimate" while any meal is stale, otherwise "✓ Save …" in the
    `confirm` variant.
  - Keep the title, live region, scroll-to-top and announcement from 0.4.2.

- [ ] **Step 4: Run** `npx jest MealReview && npm run typecheck && npm run lint && npm run format:check`.
  Expected: it passes.

- [ ] **Step 5: Commit** with the message "The meal check prices meals and saves what it showed".

### Task 6: Every new meal goes through the check

**Files:**
- Modify: `apps/app/src/components/meals/MealForm.tsx`, `apps/app/src/screens/MealsScreen.tsx`
- Test: `apps/app/src/__tests__/MealsScreen.test.tsx`

**Interfaces:**
- Consumes: `MealReview` from Task 5, and `POST /api/v1/meals/estimate`.
- Produces: the `MealForm` prop `estimate` with the same type as MealReview's. MealsScreen supplies
  `estimate` by calling the endpoint, and `logMeals` sends each body's `foods`.

- [ ] **Step 1: Write the failing tests** in `MealsScreen.test.tsx`, with the mocked fetch answering
  `/api/v1/meals/estimate`:
  - `a meal with no time words is checked before saving`: type "chicken salad", press "Read meal".
    Expect "Step 2 of 2: check and save", no POST `/api/v1/meals` yet, and no `read-text` call.
    Then "✓ Save meal" posts with `foods` and `timezone` 'Asia/Tokyo'.
  - `words with a time are read, then priced`: read-text is called, then estimate.
  - Replace the existing tests that expected "Log meal" to save directly.

- [ ] **Step 2: Run** `npx jest MealsScreen`. Expected: the new tests fail.

- [ ] **Step 3: Implement.**
  - In `MealForm`, the main button is always "Read meal" when `estimate` is given. When
    `namesATime` holds, call `read` first, as now. Otherwise make one draft from the form. Open
    `MealReview`.
  - Remove the lone-meal-saved-as-typed path.
  - A `read` failure keeps today's message and falls back to the form's time for the check.

- [ ] **Step 4: Run** `npx jest && npm run typecheck`. Expected: it passes.

- [ ] **Step 5: Commit** with the message "Every new meal goes through the check".

### Task 7: Edit, add to and redo meals from the day card

**Files:**
- Modify: `apps/app/src/components/meals/MealDayCard.tsx`, `apps/app/src/screens/MealsScreen.tsx`
- Test: `apps/app/src/__tests__/MealDayCard.test.tsx` (create), `MealsScreen.test.tsx`

**Interfaces:**
- Consumes: `MealReview`, and `PATCH /api/v1/meals/{id}` with `foods`.
- Produces: new `MealDayCard` props `estimate`, `onChange(id, body: MealPatch)` and
  `onDelete(meal)`. The "Every meal" list's "Change" opens the same Edit check.

- [ ] **Step 1: Write the failing tests.**
  - `meals logged here show Edit, Add to this meal, Redo estimate and Delete, imported ones none`.
  - `Edit opens the check with saved foods and no estimate call`.
  - `Add to this meal prices the new words and appends their foods`:
    - Type "a banana" and press "Read meal".
    - `estimate` is called with `[{description: 'a banana'}]`.
    - The check shows the old foods plus Banana.
    - Saving PATCHes `description: '<old>, a banana'`, the combined `foods`, and `timezone: null`.
  - `Add to a meal with no saved foods prices the combined words`.
  - `Redo estimate prices the words and shows Was`.
  - `Edit of an older meal with no foods offers Update estimate`.

- [ ] **Step 2: Run** `npx jest MealDayCard MealsScreen`. Expected: the new tests fail.

- [ ] **Step 3: Implement** to match mockup panel 4.
  - The check opens inside the card, under the meal.
  - "Was" uses the meal's `est_` values when `est_kcal` isn't null.
  - After saving, `refreshAll()` runs and the card shows "Meal changed. <calories> calories."

- [ ] **Step 4: Run** all the app checks: `npm run typecheck && npm run lint && npm run format:check && npm run api:check && npx jest`.
  Expected: all pass.

- [ ] **Step 5: Commit** with the message "Edit, add to and redo meals from the day card".

### Task 8: Emulator test, version and release notes

**Files:**
- Modify: `apps/app/scripts/android-e2e/signed_in_test.py`, `apps/app/app.config.ts`,
  `apps/app/src/__tests__/healthService.test.ts`, `apps/app/README.md` (if it describes meal
  logging)
- Create: `apps/app/store/release-notes/0.5.0.txt`

- [ ] **Step 1: Update `log_a_meal`.**
  - Type "Test porridge", press "Read meal", and expect "Test food" and "300 cal" in the check.
  - Press "Remove Test food", then "Undo", then "✓ Save meal".
  - The server must store `est_kcal == 300.0` and `carbs_g == 33.0`, and the fake Claude must
    receive one estimate call before the save.
- [ ] **Step 2: Update `say_two_meals`.**
  - After "Read meal", press "✓ Save 2 meals". The stored values don't change.
  - Add a step: on today's card, press "Redo estimate" on Test porridge, then "✓ Save meal", and
    check the meal still has 300 kcal.
- [ ] **Step 3: Set the version to 0.5.0** and update the assertion. Write the release notes, under
  500 characters, in the spec's style, for example: "Every meal is checked before it is saved. See
  each food with its calories, remove one with ✕ or change its amount with − and +. Under today's
  totals, edit a meal, add to it, or redo its estimate."
- [ ] **Step 4: Run** `python -m py_compile apps/app/scripts/android-e2e/signed_in_test.py`, all the
  app checks, and the server suite. Expected: all pass. The emulator run itself happens on the pull
  request (`launch` check).
- [ ] **Step 5: Commit** with the message "0.5.0: meal check with foods, edit and add to meals".
