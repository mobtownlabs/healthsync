# Meal review as a clear second step Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make it plain that reading a meal did something and that one more press saves it.

**Architecture:** A new `confirm` button style in the design system, a first button whose label follows what the press will do, and a titled, tinted review box that is announced and scrolled into view.

**Tech Stack:** Expo, React Native, TypeScript, jest with @testing-library/react-native, the Python emulator test in `apps/app/scripts/android-e2e/`.

**Spec:** `docs/superpowers/specs/2026-12-18-meal-review-step-design.md`

## Global Constraints

- UI text has no colons or double hyphens used as dashes.
- Status colours always come with a text label; colour is never the only signal.
- Copy, exactly: `Read meal`, `Log meal`, `Reading your meal`, `Step 2 of 2: check and save` (as approved in the spec; it is a heading, so the colon is kept), `✓ Save meal`, `✓ Save 2 meals`.
- App checks: `npm run typecheck`, `npm run lint`, `npm run format:check`, `npx jest`, all in `apps/app`.

## Review Focus

1. Text that stops naming a time while typing (deleting "at 8") switches the button back to `Log meal`. Pinned in Task 2.
2. After a read fails, the same text saves as typed, so the button says `Log meal` then. Pinned in Task 2.
3. Dark mode: dark text on the green button stays readable (`#191919` on `#0aac23`, about 6:1). Pinned in Task 1 by asserting the text colour.
4. Pressing Back from the review and reading again shows the review title again. Pinned in Task 3.
5. One meal versus several: `✓ Save meal` and `✓ Save 2 meals`. Pinned in Task 3.

---

### Task 1: `confirm` button style

**Files:**
- Modify: `apps/app/src/components/ui/Button.tsx`
- Test: `apps/app/src/__tests__/Button.test.tsx` (create if missing)

**Interfaces:**
- Produces: `ButtonVariant` gains `'confirm'`. Background `status.good`, border the same, text colour `#191919` in both modes, bold.

- [ ] **Step 1: Write the failing test** `it('confirm is green with dark text in light and dark mode')`: render `<Button title="✓ Save meal" variant="confirm" onPress={jest.fn()} />` under each colour scheme (mock `useColorScheme`), assert the pressable's flattened style has `backgroundColor: '#0aac23'` and the text's flattened style has `color: '#191919'`.
- [ ] **Step 2: Run** `npx jest src/__tests__/Button.test.tsx`. Expected: FAIL (no such variant).
- [ ] **Step 3: Implement** the variant in `Button.tsx`. Add an `AppText` colour override for it, or a `onGood` tone, whichever is smaller.
- [ ] **Step 4: Run** the test again. Expected: PASS.
- [ ] **Step 5: Commit** `Add a confirm button style`.

### Task 2: the first button says what it will do

**Files:**
- Modify: `apps/app/src/components/meals/MealForm.tsx`
- Test: `apps/app/src/__tests__/MealsScreen.test.tsx`

**Interfaces:**
- Consumes: `namesATime(text: string): boolean` from `@/lib/mealText`.
- Produces: the form's main button title is `Read meal` when `read && onSaveAll && text.trim() !== unread && namesATime(text.trim())`, else `saveLabel`. Its `loadingTitle` is `Reading your meal` in the first case.

- [ ] **Step 1: Write the failing tests**
  - `it('says Read meal while the text names a time, and Log meal otherwise')`: open the form, type `eggs at 8`, expect `Read meal`; change to `eggs`, expect `Log meal` and no `Read meal`.
  - `it('says Log meal for text that could not be read')`: make read-text fail, type `eggs at 8`, press `Read meal`, then expect the button to say `Log meal`.
  - Update existing tests that press `Log meal` on text naming a time to press `Read meal`.
- [ ] **Step 2: Run** `npx jest src/__tests__/MealsScreen.test.tsx`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the label in `MealForm.tsx`, computing it from the current description each render.
- [ ] **Step 4: Run** the tests again. Expected: PASS.
- [ ] **Step 5: Commit** `Meal form button says Read meal when it will read the text`.

### Task 3: the review is a titled step with a green save button

**Files:**
- Modify: `apps/app/src/components/meals/MealReview.tsx`, `apps/app/src/components/ui/Screen.tsx`, `apps/app/src/components/ui/index.ts`
- Modify: `apps/app/scripts/android-e2e/signed_in_test.py` (lines that tap `Log meal` then `Save 2 meals` for the sentence step)
- Test: `apps/app/src/__tests__/MealsScreen.test.tsx`

**Interfaces:**
- Consumes: `confirm` variant from Task 1.
- Produces: `useScrollToTop(): () => void` exported from `Screen.tsx` and the `ui` index, from a context `Screen` provides (a no-op outside a `Screen`). It scrolls the screen's ScrollView to y 0, animated.

- [ ] **Step 1: Write the failing tests**
  - `it('shows the review as step 2, announced, with a green save button')`: read two meals, expect the text `Step 2 of 2: check and save` with `accessibilityRole="header"`, expect `AccessibilityInfo.announceForAccessibility` called with it, and expect a button `✓ Save 2 meals`. Remove one meal and expect `✓ Save meal`.
  - `it('shows the step title again after Back and a second read')`.
  - Update existing presses of `Save 2 meals` / `Save meal` in the review to the new titles.
- [ ] **Step 2: Run** `npx jest src/__tests__/MealsScreen.test.tsx`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement**
  - `Screen.tsx`: provide the scroll context and `useScrollToTop`.
  - `MealReview.tsx`: wrap the content in a box with `backgroundColor: theme.seriesBand`, `borderColor: theme.series`, `borderWidth: 1`, `borderRadius: radius.md`, `padding: space.md`. Put the bold title first, then the existing "Check what was understood, then save." line. On mount, call `scrollToTop()` and `announceForAccessibility(title)`. Save button uses `variant="confirm"` and the `✓` titles.
- [ ] **Step 4: Run** `npx jest`, `npm run typecheck`, `npm run lint`, `npm run format:check`. Expected: all pass.
- [ ] **Step 5: Update the emulator test**: tap `Read meal` instead of `Log meal` before the review, and `✓ Save 2 meals` instead of `Save 2 meals`. Leave the plain `Log meal` tap for the meal without a time. Run `../../.venv/bin/ruff check scripts` from `apps/app`. Expected: clean.
- [ ] **Step 6: Commit** `Meal review is a titled step with a green save button`.

### Task 4: version and notes

**Files:**
- Modify: `apps/app/app.config.ts` (version `0.4.2`), `apps/app/src/__tests__/healthService.test.ts` (the version assertion), create `apps/app/store/release-notes/0.4.2.txt`.

- [ ] **Step 1:** Bump the version in both files and write the notes: `Logging a meal you said or typed is now two clear steps. Read meal shows what was understood, then a green Save button saves it.`
- [ ] **Step 2: Run** `npx jest` and the other app checks. Expected: all pass.
- [ ] **Step 3: Commit** `0.4.2`, push the branch and open a pull request. The emulator test (`launch`) must pass before any build.
