# Meal check: "Anything else?" in place of the carbs box

Approved by the owner on Dec 20, 2026.

## Why

A photo can miss a food, or the person remembers a drink or a side before saving. They want to add it on the check, before the meal is locked in. The carbs boxes are not needed.

## Design

- The check (`MealReview`) loses "Carbs in grams (optional)".
- In its place, "Anything else? (optional)". With text in it, the main button reads Update estimate. That prices only the new words (`POST /meals/estimate` with just them) and appends their foods to the meal's food list. Rows the person already changed or removed keep their state. The words join the description as `<description>, <added>`, and the box empties.
- An empty box changes nothing. Saving works as before.
- If the description was also edited, Update estimate does what it does today (prices the whole meal), with the added words joined first.
- If the added words cannot be priced, the box keeps its text and the check shows why, as for any estimate failure.
- Carbs the person states in a sentence are still saved as counted carbs and shown in the total. They just have no box to change them on the check.
- The first meal form loses its carbs box too (owner, Dec 20). A saved meal's counted carbs are kept when it is edited; the app no longer clears them.
- Add to this meal on a saved meal is unchanged.
- The description limit (500) still holds: the box takes only the room left.

## Approaches

1. Price only the added words and append (chosen). Keeps the person's edits and costs one small estimate.
2. Add the words to the description and re-price the whole meal. Simpler, but throws away the person's row changes, which the check already warns about.

## Release

App 0.5.2. The emulator step that typed carbs on the check adds an item instead.
