# Saved meals: log a meal you have had before in one tap and a Save

Owner-approved 2026-12-23.

## Why

The owner eats the same meals often (a yogurt bowl with chia, hemp and flax and an oat milk cortado
most mornings). Logging one again should not mean retyping it, taking a new photo, or paying for
another Claude call to estimate what was already estimated and approved. Fast logging keeps logging
going, and Claude is used only for food that is actually new.

## What the person sees

- At the top of the meal form in the app and of the website's Meals page, a list "Your breakfasts"
  (or lunches, snacks, dinners, whichever fits the time of day now), with the others one tap away
  ("Show lunches, snacks, dinners").
- Each entry is a meal's description and how many times it was logged ("· 21×"), most frequent first.
- A tap opens the existing check screen (option B, the owner's pick) with the time set to now and the
  foods and numbers already priced. The person can change amounts with − and + (free, it scales the
  saved estimate), remove a food (free), or add one (one Claude call, for that food only), then Save.
- Each entry has "Don't suggest", which hides it from the list.

## Rules

- **The list:** meals logged in healthsync (sources web, app, mcp, so not Clarity imports) in the
  last 90 days that have approved foods (`est_foods`). One-off meals are included.
- **Same meal:** the same foods with the same amounts, compared after trimming and lower-casing.
  A changed meal (the bowl plus a banana) is its own entry; the original stays.
- **Which group:** from the usual local time of that meal's logs. Breakfast before 10:30, lunch
  10:30 to 14:30, dinner 17:00 to 21:30, snack otherwise (call: the builder may tune these
  boundaries, they are not the owner's). The entry takes the group most of its logs fall in.
- **No Claude call on an unchanged re-log:** the new meal copies `est_foods` (and so the `est_`
  sums) and `food_tags` from the latest log of that entry, so neither the nutrition estimate nor the
  food grouping runs. Changing amounts or removing foods also needs no call. Only added foods are
  estimated.
- **Don't suggest** is stored per person, keyed by the meal's identity, and survives new logs of it.
  There is a way to undo it (call: a "Hidden meals" list under the suggestions, or Undo right after).
- Duplicate rules are unchanged (a meal within 2 minutes of another is a duplicate).

## Approaches

- **Computed from history (chosen).** Suggestions are built on each request from the meals already
  stored, plus a small table of hidden entries. Nothing to keep in step, and every approved meal is
  already there.
- A saved-meals table filled on every log: faster reads, but a second copy of each meal that must
  follow edits and deletes. Not needed at one person's volume.
- Favourites the person stars by hand: the owner asked for the system to remember on its own.

## Pieces

- `meals.py`: `suggestions(session, now)` returning entries grouped by meal time, and hiding.
  It goes through `queries.py` or `meals.py` like other reads, and the MCP tools may later use it.
- A `hidden_meals` table (`UserOwned`, unique on `user_id` plus the meal identity), with a migration.
- API: `GET /api/v1/meals/suggestions`, `POST /api/v1/meals/suggestions/hide` (and unhide). Logging
  a suggestion reuses `POST /api/v1/meals` with its foods, and with the source meal's id so the food
  tags can be copied.
- App: the list in the meal form, opening the check (`MealReview`) with the foods priced.
- Website: the same list on the Meals page, opening its form filled in.
- Dark mode checked by screenshot, as every UI change is.

## Not in scope

Merging similar but not identical meals, portions as a slider, suggestions on Home, and Clarity
meals without approved foods.
