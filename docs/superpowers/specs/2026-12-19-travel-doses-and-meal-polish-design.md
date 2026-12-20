# Dose times while traveling, and meal check polish (0.5.1)

Approved by the owner on Dec 19, 2026.

## Why

A dose logged on a phone in another time zone is saved at the same clock time on the profile's clock, so it lands at the wrong moment and the next-dose countdown is off. Meals had this problem and 0.4.1 fixed it by sending the phone's zone. The meal check in 0.5.0 also left a list of small items (PR #60, "Deferred items"), which the owner asked to finish.

## Goals

1. Doses logged from the app are stored at the moment they were taken, wherever the phone is.
2. The meal check's deferred items are fixed.

## Non-goals

- Dose schedules stay on the profile's clock. Whether a schedule follows the traveler is a separate decision.
- The `log_dose` MCP tool does not change. It has no phone and keeps the profile's zone.
- Reminders do not change. They already fire at an absolute moment.

## Anti-goals

- A dose sent without a zone, from an older app, must be stored exactly as before.
- No meal or dose saved at a different moment from the one the person entered.

## Approaches

1. **Send the phone's zone with each dose (chosen).** The same `PhoneZone` field and conversion meals use. Small, proven by meals since 0.4.1.
2. Store a zone per dose. Needs a migration and changes every reader. Not needed to get the moment right.
3. Convert in the app before sending. The app would need the profile's zone, and old servers would get the wrong time.

## Design

### Doses

- `DoseIn` gets `timezone: PhoneZone`. When it is set and `when` has no zone, `when` is read on that zone's clock and converted to the profile's clock (`timefmt.tz()`), then stored naive as today.
- The app sends `timezone: phoneTimeZone()` from the dose form and from the quick log button on the Doses screen.

### Meal check items

1. ✕, − and + are 44 px square. The amount box has a fixed width, so the row does not shift while typing.
2. Edit, Add, Redo and Delete stay visible on the day card while Add is open.
3. One meal edit open at a time across the day card and the Every meal list. Opening one closes the other.
4. When a meal's description has no room left for Add (the field's maxLength would be 0 or less), Add shows "This meal is full. Use Edit to change it." instead of the field.
5. With every food removed, a carbs-only change keeps Save blocked with the same "Every food is removed" message. Only changed words unblock it.
6. Amounts: ¼, ¾ and ⅓ are read as numbers. "2 x 8 oz" steps the count before the x ("3 x 8 oz"). Plurals: "shoe" to "shoes", "loaf" to "loaves", "half" to "halves", and back.
7. Server: empty or blank food names are refused (400). Empty amounts stay allowed, since Claude sometimes gives none. `docs/api.md` and the estimate docstring state that given foods must come back as many. Tests for more than 12 foods, `foods: []`, the `api_key_refused` 400, a POST with foods joining a Clarity meal, and a firmer 404 check.
8. App props for changes are typed `MealPatch`. The Add test checks `timezone: null`.
9. Emulator test: `scroll_to` waits while an estimate is loading instead of giving up.

### Release

App 0.5.1, with release notes.

## Left to the builder

The exact layout values within the stated sizes, and test names.
