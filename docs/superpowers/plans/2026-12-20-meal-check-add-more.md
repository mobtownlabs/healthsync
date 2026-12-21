# Meal check "Anything else?" Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the carbs box on the meal check with an optional "Anything else?" box that prices only the added words and appends their foods.

**Architecture:** `reviewState.ts` gains a per-meal `more` text and pure helpers for adding; `MealReview.tsx` swaps the field and runs the add before the usual re-price in `update()`. App 0.5.2.

**Tech Stack:** Expo / React Native / TypeScript, jest with @testing-library/react-native 14 (async `render` and `fireEvent`).

**Spec:** `docs/superpowers/specs/2026-12-20-meal-check-add-more-design.md`

## Global Constraints

- Field label exactly `Anything else? (optional)`.
- Failure copy exactly `Those foods could not be estimated. Try again, or clear the box to save without them.`
- UI text has no colons or double hyphens used as dashes.
- Added words join as `<description trimmed>, <more trimmed>`; the description stays within 500 characters (`maxLength` of the box is `500 - description.trim().length - 2`; the box is hidden when that is below 1).
- Counted carbs from a sentence (`Draft.carbs`) are still saved and shown. Both carbs boxes go, the check's and the first meal form's (`MealForm.tsx`).
- Each meal's added foods are priced with `estimate([{ description: more }])`, one call per meal with added words, never with the old words.

## Review Focus

- Added words while every food is removed: the meal is not blocked, and after Update estimate only the new foods are live.
- Added words plus a typed amount on an old row: both apply, the add first, then the usual foods re-price, with no "replaced" notice.
- Added words plus changed description: one whole-meal estimate of the joined words, no separate add call.
- Two meals, only one with added words: the other is not re-priced.
- New rows' keys never collide with existing rows' keys (Undo and Remove act on the right row).

---

### Task 1: "Anything else?" on the check

**Files:**
- Modify: `apps/app/src/components/meals/reviewState.ts`
- Modify: `apps/app/src/components/meals/MealReview.tsx`
- Test: `apps/app/src/__tests__/MealReview.test.tsx`, `apps/app/src/__tests__/reviewState.test.ts`

**Interfaces:**
- Produces in `reviewState.ts`:
  - `Item.more: string` (opens as `''`).
  - `isStale(i)` is also true when `i.more.trim()` is non-empty; `isBlocked(i)` is false when it is.
  - `joinMore(i: Item): Item` gives `description` joined with `more` and `more: ''`.
  - `addFoods(i: Item, foods: MealFood[]): Item` gives `joinMore(i)` plus rows from `foods` appended with keys above every existing key, `priced: true`, and `priced.description` set to the joined words (so only typed amounts can keep it stale).
- `MealReview.update()`: for each stale meal with `more`, if `wordsMoved` it is `joinMore` then priced by the normal path; otherwise one `estimate([{ description: more.trim() }])` call, then `addFoods`, or on failure or no foods the error banner with the exact failure copy and `more` kept. Then the normal `price(items.filter(isStale))` runs on what is still stale.

- [ ] **Step 1: Write the failing tests** in `MealReview.test.tsx`, replacing the two carbs-box tests (`with every food removed, a carbs change…` and `changing only the carbs…`):
  - `there is no carbs box on the check`: `queryByLabelText('Carbs in grams (optional)')` is null.
  - `added words price only the new foods and append them`: estimate returns FOODS then `[food('Banana','1 medium',105,1,27)]`; after typing `and a banana` in `Anything else? (optional)`, the button reads `Update estimate`; pressing it calls estimate with `[{ description: 'and a banana' }]`; then `✓ Save meal` saves `description: 'Eggs and toast, and a banana'` and four foods in order, Banana last.
  - `added words keep earlier row changes`: remove Butter, add `and a banana`, update; saved foods are eggs, toast, banana (Butter stays removed); no `Your food changes were replaced` notice.
  - `added words unblock a meal with every food removed`: remove all three, type in the box; `Update estimate` shows.
  - `added words with changed description price the whole meal once`: change `What you ate` to `Eggs, toast and jam`, add `and a banana`; the second estimate call is `[{ description: 'Eggs, toast and jam, and a banana' }]` and there is no third call.
  - `when the added foods cannot be estimated, the box keeps its words`: second call rejects; banner shows the exact failure copy, the box still holds `and a banana`, and Save is not shown.
  - `counted carbs from a sentence are still saved`: `draft({ carbs: '40' })` saves `carbs_g: 40`.
  - In `reviewState.test.ts`, `addFoods gives new rows keys above the existing ones`.
- [ ] **Step 2: Run** `cd apps/app && npx jest src/__tests__/MealReview.test.tsx src/__tests__/reviewState.test.ts`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the Interfaces above. In `MealReview.tsx` remove the carbs `TextField`, the carbs check in `problem()`, and put the `Anything else? (optional)` `TextField` (multiline) where the carbs box was.
- [ ] **Step 4: Run** the same jest command, then `npm run typecheck && npm run lint && npm run format:check && npx jest`. Expected: all pass.
- [ ] **Step 5: Commit** `Meal check: Anything else in place of the carbs box`.

### Task 2: Emulator step and 0.5.2

**Files:**
- Modify: `apps/app/scripts/android-e2e/signed_in_test.py` (`log_a_meal`)
- Modify: `apps/app/app.config.ts`, `apps/app/src/__tests__/healthService.test.ts` (version 0.5.2)
- Create: `apps/app/store/release-notes/0.5.2.txt`

- [ ] **Step 1:** In `log_a_meal`, after Undo and before `✓ Save meal`, type `and a test apple` into `Anything else? (optional)`, tap `Update estimate`, check a second `Test food` row shows, then save. The stored row becomes `(None, "app", 600.0)` and its `detail` is `Test porridge, and a test apple`; update the two queries that read `detail = 'Test porridge'` and the list check accordingly. With no carbs box, the stored row is `(None, "app", 600.0)`.
- [ ] **Step 2:** Version 0.5.2 in `app.config.ts` and `healthService.test.ts`. Release notes text exactly: `Add foods the photo missed on the meal check with the new Anything else box. The carbs box on the check is gone.`
- [ ] **Step 3: Run** `cd apps/app && python3 -m py_compile scripts/android-e2e/signed_in_test.py && npx jest`. Expected: pass.
- [ ] **Step 4: Commit** `0.5.2: Anything else on the meal check`.
