# Meal logging: make the review a clear second step

## Why

When a typed or dictated meal names a time, the app reads it with Claude and swaps the form for a review in place. The review's button looks the same as the first one (blue), with one grey line of text above it, so it is easy to think nothing happened and leave without saving.

## Goals

- It is plain that the first press did something, and that one more press saves.
- The first button says what it will do.
- Colour helps but is never the only signal (the app's rule for status colours).

Non-goals: changing how meals are read, the photo button, or editing a meal. Anti-goal: anything that could save a misread time before the person sees it.

## Approaches

1. Change only the save button's colour. Quick, but colour alone is easy to miss.
2. **Chosen.** Make the review look like a step of its own: a button that says what it will do, a titled box, and a distinct save button.
3. Skip the review when Claude is sure, with Undo. Fewest taps, but a misread time is saved unseen.

## Design

- **First button** in the new meal form: **Read meal** while the description names a time and will go to Claude, otherwise **Log meal** (saves at once, as now). The label follows the text as it is typed. While Claude reads, it says "Reading your meal".
- **Review**: a tinted box with a border, titled **Step 2 of 2: check and save**, then the existing line "Check what was understood, then save." Screen readers announce the title when it appears, and the screen scrolls so the title is in view.
- **Save button**: a new `confirm` button style, green (the theme's `good` colour) with dark text and a check mark: **✓ Save meal** or **✓ Save 2 meals**. Back stays a grey outline button.
- The editing form (Save changes) is unchanged.

## Tests

- App tests: the label switches between Read meal and Log meal; the review shows its title; the save button uses the confirm style.
- The emulator test taps **Read meal** instead of Log meal for the sentence step, and **✓ Save 2 meals**.

## Left to the builder

The exact tint of the box in light and dark mode, taken from existing theme colours; how the scroll into view is done.
