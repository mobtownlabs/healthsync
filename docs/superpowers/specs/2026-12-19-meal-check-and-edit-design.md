# Check every meal before saving, then edit, add to or redo it

Approved by the owner on Dec 19, 2026, as four parts: always check, meals under the day's totals
with Edit, Add to this meal and Delete, Redo estimate, and imported meals left read-only.

## Why

In 0.4.2 most meals skip the check. The app reads a meal with Claude only when the words name a
time or a meal word ("at 8", "lunch"), and a single meal with no time is saved as typed. So "chicken
salad and rice" is saved at once and the screen turns green. Even when the check shows, it holds the
words and the time, not the calories, because nutrition is estimated only after saving.

The owner wants the numbers to be right before they count, because daily totals and glucose
comparisons are built on them. After saving, they want to correct a meal, add something they forgot,
or have the estimate done again, from where they see the day's totals.

## Goals

1. **Every meal logged in the app goes through the check.** That covers typed, dictated and photo
   meals, one or several. The check shows the time, each food with its amount and calories, and the
   meal's totals (calories, carbs, protein, fat, fiber). Nothing is saved before the person presses
   the green ✓ Save.
2. **What the person approved is what is stored.** The foods shown in the check are saved with the
   meal. The server does not estimate it again on save.
3. **The check can be corrected.**
   - Change the words, then press "Update estimate".
   - Remove a food.
   - Change a food's amount, then press "Update estimate".
   - Change the time or the carbs.
4. **The day's meals show under the day's totals**, on the day card at the top of the Meals screen.
   Each meal logged in healthsync has three actions.
   - **Edit** opens the same check, filled in with that meal and its saved foods.
   - **Add to this meal** asks "What else did you have?". It opens the check with the meal's foods
     plus the new ones, and the new total.
   - **Delete** asks first, as now.
5. **Redo estimate** on each meal estimates it again from its words. It opens the check with the new
   foods next to the old total, and saves only when the person presses ✓ Save.
6. **Meals imported from Clarity stay read-only**, as now. They show under the totals with no
   actions.

## Non-goals

- Logging meals through Claude (the `log_meal` MCP tool) and the Flask website's Meals tab keep
  working as now. They save, then estimate.
- No redo of older meals in bulk. That spends the owner's Anthropic credit and needs their OK.
- No food database or barcode scanning. Estimates still come from Claude.
- No change to the duplicate rules in `db/dedupe.py`.

## Anti-goals

These would make this a failure even if it technically works.

- A meal is saved, or its numbers change, without the person pressing ✓ Save.
- The saved numbers differ from the numbers the check showed.
- A meal is lost because Claude, the network or the API key failed. A meal must always be savable
  without an estimate. It is then estimated later, as now.
- The check is slow enough that people give up. No more Claude calls than needed. The words are
  read for times only when they name one, as now, and one estimate call covers every meal in the
  check. That makes at most two calls in a row.

## Constraints

- Claude is called only with the person's own Anthropic key, as now (`meal_ai.ask`,
  `meal_tags.api_key_for_current_user`). Only the words, food names and amounts are sent, never
  other health data.
- The app talks only to `/api/v1`. Run `healthsync openapi` and `npm run api:types` after the API
  changes.
- Estimates use the existing prompt and checks (`NUTRITION_SYSTEM`, `_foods` and its `_LIMITS` in
  `meal_tags.py`), so meals checked in the app and meals estimated later stay consistent.
- Foods sent by the app are checked on the server with the same rules as Claude's: names and amounts
  are plain text with length limits, numbers are non-negative, at most 12 foods, sums within
  `_LIMITS`. A list that fails is refused with a 400 and a sentence. It is never stored.
- Times follow the time zone rules from 0.4.1. New meals send the phone's zone, edits send none.
- UI text has no colons or double hyphens used as dashes. Status colours always come with a text
  label.
- The Android emulator test (`apps/app/scripts/android-e2e/signed_in_test.py`) must exercise the
  check and a save. Update it for the new button titles.
- Version 0.5.0, with release notes in `apps/app/store/release-notes/0.5.0.txt`.

## Approaches considered

1. **Estimate before saving, store what was approved (chosen).** A new endpoint estimates meals
   without saving them. Saving and editing accept the approved foods. One extra Claude call happens
   before the check shows. The numbers the person sees are the ones that count.
2. **Save first, then show the estimate for confirmation.** This is faster to first save, but a meal
   with wrong numbers counts until the person notices, which is what the owner wants to avoid.
3. **Re-estimate on the server when saving.** This is simpler for the app, but Claude can answer
   differently the second time, so the saved numbers could differ from what was approved. Rejected.

## Design

### Server

- **`POST /api/v1/meals/estimate`** takes `{"meals": [{"description", "carbs_g"?, "foods"?}]}`, at
  most `meal_text.MAX_MEALS` meals. It returns `{"meals": [{"foods": [...], "totals": {kcal,
  carbs_g, protein_g, fat_g, fiber_g}}]}` in the same order. It saves nothing.
  - Without `foods`, it estimates from the description, as `estimate_nutrition` does, with the
    logged carbs as a hint.
  - With `foods` (names and amounts only, from a corrected check), it asks Claude for exactly those
    foods at those amounts, so a removed food stays removed and a changed amount is priced.
  - All the meals of one request go in one Claude call.
  - It goes through `meal_ai.ask` (own key, daily limit, errors as `MealHelpError`) with its own
    `Task` and throttle. Its daily limit is higher than the photo limit, since each check and each
    "Update estimate" is one call. The builder picks the number.
  - Errors: 400 with no key, 429 at the daily limit, 502 or 504 when Claude fails. The app then
    shows the check without numbers, and saving is still allowed.
- **`POST /api/v1/meals` and `PATCH /api/v1/meals/{id}`** accept an optional `foods` list, checked
  as above.
  - With `foods`, the server stores them in `est_foods` and sets the `est_` sums. The meal is not
    estimated again. Food tags are still worked out after saving, as now.
  - Without `foods`, behaviour is unchanged: estimate after saving, or on PATCH forget the estimate
    when the words or carbs change.
  - On PATCH, `foods` with an unchanged description replaces the estimate. That is how "Redo
    estimate" and a corrected amount are saved.
- **`GET /api/v1/meals`** rows already carry `est_foods` and `logged_here`. The day card uses them.
- `docs/api.md` documents the endpoint and the `foods` field. `tests/test_api.py` covers:
  - estimate without saving, with and without foods
  - saving with foods stores exactly those numbers and makes no Claude call
  - bad foods are refused
  - another user's meal cannot be changed
  - no key gives a 400

### App

- **The meal form** (`MealForm.tsx`). The main button always says "Read meal".
  - When the words name a time or a meal word, the app reads them with `read-text` first, as now.
    Otherwise it uses the form's time.
  - Then it calls `estimate` for all the meals at once, and shows the check.
  - The "saved as typed" path for a lone meal with no time goes away.
- **The check** (`MealReview.tsx`) keeps its look, the titled "Step 2 of 2: check and save" box and
  the green ✓ Save. For each meal it shows:
  - the words, the time and the optional carbs, as now
  - each food with its amount and calories, a Remove button, and an editable amount
  - the meal's totals line (calories, carbs, protein, fat, fiber)
  - an "Update estimate" button, shown once the words, an amount, a removed food or the carbs have
    changed since the last estimate. ✓ Save is disabled until the estimate is up to date or the
    person chooses to save without one.
  - When there is no estimate (no key, daily limit, Claude failed), a line saying why and that the
    meal will be estimated after saving. ✓ Save still works.
  - Saving sends `foods` with each meal, so the stored numbers are the ones shown.
- **The check for an existing meal.** The same component opens in three modes.
  - **Edit**: the meal's words, time, carbs and saved foods. No estimate call until the person
    changes something and presses "Update estimate".
  - **Add to this meal**: one text field, "What else did you have?". The added words are estimated
    on their own, and their foods are added to the meal's foods. The meal's words become the old
    words, then a comma, then the added words. The check shows the combined foods and the new total.
  - **Redo estimate**: a fresh estimate from the meal's words, shown with "Was" and the old total
    next to the new one.

  All three save with PATCH and the approved `foods`, with `timezone: null`.
- **The day card** (`MealDayCard.tsx`) lists the day's meals with time, words and calories, as now.
  Under each meal logged in healthsync are Edit, Add to this meal, Redo estimate and Delete. These
  open the check in place, in the card. Imported meals show no actions.
- **The "Every meal" list** further down keeps Delete. Its "Change" opens the same Edit check, so
  there is one way to edit.
- After any save, the day card, totals and charts reload, as now. The green message names the meal
  and its calories.

## Rules settled after the builder check (Claude's calls, for the owner to check)

1. **Words and foods both edited.** When the words changed since the last estimate, "Update
   estimate" estimates from the new words, and food edits made since are dropped. The check says so
   in one line. When only foods, amounts or carbs changed, it re-prices the edited foods.
2. **A stale estimate.** While the estimate is out of date, the main button is "Update estimate" and
   ✓ Save is hidden. Saving without numbers is offered only when the estimate call failed. It then
   sends no `foods`, and the server estimates after saving, as now. Stale numbers are never sent.
3. **Editing foods in the check** (owner's request, Dec 19, see the mockups below).
   - Each food row shows its name, calories, protein and carbs, an **✕** to remove it, and its
     amount between **−** and **+**.
   - ✕ removes the food at once, with no Claude call. A "Butter removed, Undo" line takes its place
     until the check is saved or closed. Totals drop at once.
   - − and + work when the amount starts with a number ("2 large", "1 slice", "12 oz"). They step by
     1, or by ½ at 1 and below, never under ½. The food's nutrients scale in proportion at once, with
     no Claude call, and the check stays savable. Amounts read naturally ("1 slice" becomes
     "2 slices", "1 tbsp" becomes "2 tbsp").
   - Tapping the amount lets the person type any amount ("a handful", "16 oz, oat milk"). That food
     shows "not priced", and the main button becomes "Update estimate", which re-prices the edited
     foods. Amounts without a leading number have no − or +.
   - The server always adds up the foods it stores itself.
   - Mockups: `docs/superpowers/specs/2026-12-19-meal-check-mockups.png`.
4. **PATCH with only `foods`** is a change. It replaces the estimate, and on a meal joined to
   Clarity it sets the `edited` flag, so a later re-import leaves the approved foods alone.
5. **Several meals in one check** save in order, as now. Each saved meal leaves the check. If one is
   refused (duplicate or a bad food list), the check stays open with the rest and the server's
   sentence, and the meals already saved are kept.
6. **Refused foods.** If the server refuses a food list on save, its sentence shows in the check,
   which stays open so the person can fix the list or update the estimate.
7. **Add to a meal with no saved foods** estimates the combined words, old and new, so the total is
   complete. **Redo estimate** is offered on every meal logged in healthsync, joined to Clarity or
   not.

## Left to the builder

- The daily limit for estimates.
- How "Was" and the old total are shown in Redo estimate.
- Component split, for example a `MealFoods` component used by the check and the day card.
- Test names and fixtures, with made-up meals only.
