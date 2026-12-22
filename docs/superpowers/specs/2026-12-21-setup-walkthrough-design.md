# First sign-in setup walkthrough

Date: 2026-12-21. Builds on the recent Home (PR #66), so it starts after that merges.

## Why

A new person signs in and lands on Home with empty cards. Connections sits under More, nothing
says what to connect or why, and the Claude connector (an address to paste into Claude) is the step
people are most likely to miss. Sex, birth date and height drive the healthy ranges, so without them
some Home cards give no verdict.

## Goals

- The first time an account signs in to the app, a short guided setup runs before Home.
- Every screen can be skipped. Nothing is required.
- Until setup is complete, Home shows a checklist card with what is left, each item one tap away.
- The walkthrough can be run again from More.
- Finished or skipped is remembered per account on the server, so it shows once per person across
  phones, reinstalls and the web.

## Non-goals

- No change to sign-up or invites, which stay on the website.
- No change to how any source connects. The walkthrough reuses the Connections screen's cards.
- The Flask website gets no walkthrough.

## Anti-goals

- Blocking someone who only wants one thing (a Clarity upload, or only Claude).
- Showing the walkthrough to accounts that are already set up (the owner included).
- A second copy of the connect flows that drifts from the Connections screen.

## Approaches considered

- **Remembered on the server, per account (chosen).** One new column on `users`, set by the app.
  Shows once per person anywhere.
- Remembered on the phone. Reappears on every new phone, reinstall and the web.
- Worked out from data alone (show while nothing is connected). Cannot remember a Skip.

## The design

### When it shows

- After sign-in, when `setup_done` is false, the app opens the walkthrough instead of Home.
- Finishing or skipping through the last screen sets `setup_done`. Skip on any screen moves to the
  next screen; "Skip setup" on the first screen ends it at once.
- The migration marks every existing account as done, so nobody who uses healthsync today sees it.
  It changes a timestamp only and deletes nothing.
- More gains **Set up healthsync**, which runs the walkthrough again at any time.

### The screens

Each screen has a title, a short body, **Next** and **Skip**, and a progress line ("2 of 4").

1. **Welcome.** "healthsync brings your glucose, sleep, activity and meals together, and lets you ask
   Claude about them. Setup takes about two minutes." Buttons Next and Skip setup.
2. **About you.** Time zone (filled from the phone when the profile still has the default),
   sex, birth date and height, each optional, saved with `PATCH /api/v1/me`. One line: "These set
   your healthy ranges, for example how much sleep counts as enough."
3. **Connect your data.** The Connections screen's cards, in this order: Health Connect on
   Android (Apple Health on iOS when that exists), Oura, Garmin, Strava (when available to the
   person), then a link to upload a Clarity file. A line above: "Connect what you use. You can add
   more later under More, Connections."
4. **Use it in Claude.** The connector address with a copy button, three numbered steps (open
   Claude's connector settings, add a custom connector with this address, sign in with your
   healthsync email), and a light that turns green once Claude has signed in. Button Finish.

### The Home checklist card

Above the recent cards while setup is incomplete and the card is not hidden:
"Finish setting up, 2 of 4 done", then each open item as a row that opens the right screen.

An item is done when it is actually done, checked on the server:

| Item | Done when |
|---|---|
| About you | sex, birth date and height are all set |
| A data source | Oura, Garmin or Strava is connected, or a Clarity upload succeeded |
| Phone health data | Health Connect or Apple Health has sent a batch (shown on Android and iOS only) |
| Claude | a Claude sign-in is live (`queries.claude_connection`) |

When every item shown is done the card disappears by itself. **Hide** removes it for good.
On the web, where there is no phone health step, the count is out of 3.

### Server

- `users.setup_done_at` and `users.setup_card_hidden_at`, nullable timestamps, through Alembic. The
  migration sets `setup_done_at` to now for every existing user, after a dry-run count shown to the
  owner (it updates, never deletes).
- `Me` gains `setup_done: bool`.
- `GET /api/v1/setup` returns `{"done": bool, "card_hidden": bool, "items": [{"key", "title",
  "done", "link"}]}` with keys `profile`, `source`, `phone`, `claude`, built from `accounts`,
  `connections` and `queries` (reuse `connections.connected_sources` and
  `queries.claude_connection`; no new connection rules).
- `POST /api/v1/setup` with `{"done": true}` and or `{"card_hidden": true}` sets the timestamps.
  Both are one way; running the walkthrough again from More does not reset them.

### App

- A `/setup` route outside the tabs, with the four screens as steps of one screen.
- The root layout sends a signed-in person with `setup_done` false to `/setup` once per app
  start.
- The connect cards move out of `ConnectionsScreen.tsx` into their own module so both screens use
  the same components.
- `SetupCard` on Home, fed by `GET /api/v1/setup`, refreshed with the rest of Home.
- The Android emulator test signs in as a seeded account that is marked done, and adds one run
  through the walkthrough as a new account (Skip on each screen, then Home shows the card).

## Left to the builder

- Layout, copy beyond the lines above, and the step transition.
- Whether the time zone is suggested from the phone silently or shown as a choice.
- How the root layout avoids a flash of Home before the redirect.

## Decisions made after the builder check

The designer's calls, not the owner's.

- **A data source** is Oura, Garmin (the key) or Strava connected per `connections.connected_sources`,
  or an `uploads` row of kind `clarity_csv` or `clarity_pdf` with status ok. Garmin blood pressure
  alone does not count; phone data has its own item.
- **Closing the app mid-walkthrough** brings it back on the next launch. Only Finish, Skip on the
  last screen, or Skip setup on the first screen set `setup_done`. No local "shown" state.
- **Everyone created after the migration** sees it, admins and owners included.
- **The phone item** is always returned by the server; the app shows it only where its health
  service is available on the platform (the same check the Health Connect card uses), so the web
  counts out of 3.
- **The card** shows while `card_hidden` is false and some shown item is open. `setup_done` controls
  only the redirect, so someone who skipped through still gets the card.
- **Strava** appears in step 3 only when it is available to the person; the source item is
  satisfied by any source.
- **No other gate** runs after sign-in in the app today (checked `_layout.tsx`), so the redirect is
  the only one.
