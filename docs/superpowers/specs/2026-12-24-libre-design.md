# FreeStyle Libre glucose through LibreLinkUp

## Why

A tester wears a FreeStyle Libre 3. Abbott's Libre app does not write glucose to Apple Health in
the US, so the iPhone app never sees it and healthsync has no glucose for that person. LibreLinkUp,
Abbott's app for caregivers, reads the same readings from Abbott's cloud through an API that Abbott
has not published. healthsync signs in to that API as a follower of the person and pulls their
readings.

## Goals

- A person with a Libre 2 or Libre 3 connects it once, from Connections in the app or on the website,
  and their glucose arrives in healthsync within minutes and keeps arriving.
- Libre glucose shows everywhere glucose shows today (charts, Home, the recent view, the readout, the
  visit report, the MCP tools), with no change to those features.
- When Abbott refuses the sign-in or changes the API, the person sees an amber or red light and a
  plain way to sign in again. Nothing else breaks.

## Non-goals

- Earlier history. LibreLinkUp keeps only the last 12 hours, so data starts from the moment the person
  connects. A LibreView CSV upload for history is a separate, later change.
- Following more than one person, or caregivers following someone else.
- Writing anything back to Abbott, alarms, or notifications for highs and lows.

## Anti-goals

- Storing the LibreLinkUp password. It is passed to Abbott once and dropped, as Garmin blood
  pressure does today.
- One person's Libre problem slowing or stopping anyone else's sync.
- Reading someone else's glucose. A LibreLinkUp account that follows more than one person is refused.

## Constraints

- The API is unofficial (community clients: pylibrelinkup, libre-link-unofficial-api). Since
  October 2025 every request after sign-in needs `version` (4.16.0 at the time of writing) and
  `account-id` (SHA-256 of the account's user id) headers. Both live in one place so they are easy
  to change.
- The graph endpoint returns about the last 12 hours. Missing a window loses readings for good.
- Sign-in can answer with a redirect to a regional server (US, EU, and others); the region is kept
  with the token. It can also answer that the person must accept new terms in the LibreLinkUp app
  first.
- `glucose_readings.ts` is local wall-clock time. Abbott's `FactoryTimestamp` is UTC, so it is
  converted with the person's time zone from `current_profile()`.
- Repo rules apply: secrets only in the token store, no personal data in tests (made-up readings),
  docs and UI text without colons or double hyphens used as dashes, API changes regenerate
  `openapi.json` and `schema.ts`, and every UI change is checked in dark mode.

## Approaches

1. **Poll LibreLinkUp from the server every 5 minutes** (chosen by the owner: "just hit that api every
   few minutes"). Works for every person and every phone, with no extra app. Depends on an
   unofficial API.
2. A third-party app (such as FLwatch) copies LibreLinkUp into Apple Health, and healthsync reads it
   from there as it already does. No server work, but iPhone only, another app to pay for and
   trust, and phone glucose only fills gaps.
3. LibreView CSV upload only. Official and full history, but by hand and never current.

Approach 3 stays on the list as the later history feature.

## Design

### What the person sees

Connections (app and website) gets a **FreeStyle Libre** card, after Garmin:

- Not connected: a short guide. "In the Libre app, open Connected Apps, then LibreLinkUp, and add
  yourself with the email of a LibreLinkUp account. Accept the invite in the LibreLinkUp app. Then
  sign in here with that LibreLinkUp account." Then Email and Password fields and a Connect button.
- After connecting: "Libre connected. Readings from the last 12 hours are coming in now, then every
  5 minutes." The card shows the status light, the last reading time and a Disconnect button.
- Errors, each in plain words: wrong email or password; the account follows nobody yet (accept the
  invite first); it follows more than one person; Abbott wants new terms accepted in the LibreLinkUp
  app; Abbott is limiting requests.
- Disconnect deletes the token. Readings already stored stay, like Garmin blood pressure.

The setup walkthrough counts Libre as a data source, like Oura and Garmin.

### Server

- `collectors/libre.py`, modeled on `garmin_bp.py`:
  - `start_login(email, password, store, http=None)` signs in, follows a region redirect once,
    reads the connections list, requires exactly one, and saves to the token store as `libre`:
    `{token, expires, account_id_hash, patient_id, region, saved_at}`. The password never leaves
    the function. `LoginError` messages are safe to show.
  - `sync(session, store)` calls the graph endpoint for the saved patient, stores the readings and the
    current one, and saves a renewed ticket when Abbott returns one. An expired or refused ticket
    raises an error that marks `sync_state` as failed with "Sign in to LibreLinkUp again".
  - Readings go to `glucose_readings` with `source="libre"` and `device` from the sensor (for
    example "FreeStyle Libre 3"), through the existing glucose dedupe. `SOURCE_PRIORITY["glucose"]`
    already ranks it at `"*"`, after Clarity and before the phone, so it needs no change.
  - Readings Abbott marks as out of range get `flag` "low" or "high", as Clarity's do.
  - Each run calls the connections list first. It carries the current reading, and the run checks
    that the saved patient is still the only one followed. If not, nothing is stored and the light
    turns red with "This LibreLinkUp account now follows someone else. Sign in again." (my call)
  - Spacing (my call). The graph gives points about every 15 minutes (5 on some sensors), and the
    current reading changes every minute. A current reading within 4 minutes of one already stored
    is skipped, so the series stays at most one reading per 5 minutes, like Stelo's. Charts and
    time in range already handle uneven gaps from Clarity.
  - Time zone (my call). The person's profile time zone, else the server's `TIMEZONE` setting, the
    same fallback the rest of the app uses. Rows are not rewritten when the zone changes. A repeated
    wall-clock hour at the end of DST is absorbed by the unique key and the 2-minute rule.
  - The token is written back only when Abbott returns a new one, not on every run. (my call)
- `connections.py`: `libre_start(email, password)`, `libre_disconnect()`, Libre in
  `connected_sources` and `overview`, and messages in the same style as the others. Connecting starts
  the first sync in the background (`jobs.start_first_sync("libre")`).
- `jobs.py`: a new `sync_libre()` runs Libre alone for every user who has the token, skipping
  dormant accounts like `sync_all`. One user's failure never stops the next. `sync_all` leaves Libre
  out, since the 5-minute timer owns it. (my call)
- A new CLI command `healthsync sync-libre`, and a systemd timer `healthsync-libre.timer` every
  5 minutes (`OnCalendar=*:0/5`, `RandomizedDelaySec=30`), installed by `remote-deploy.sh` like the
  sync timer. A run that finds no Libre users does nothing.
- If Abbott answers 429, that user's run stops and the next one tries again. No retry loop.
- The status light turns amber after 1 hour without a successful Libre sync. A successful sync with
  no new readings (warm-up or an expired sensor) still counts as success.
- API: `POST /api/v1/connections/libre/start` (email, password) and
  `POST /api/v1/connections/libre/disconnect`, and Libre fields in `Connections`. Website forms
  call the same functions, with CSRF.
- Wording: the MCP server instructions and tool descriptions say "CGM glucose (Dexcom Stelo or
  FreeStyle Libre)". Terms and Privacy name Abbott with the other services and say Libre data
  comes from LibreLinkUp with the person's sign-in. `TERMS_VERSION` moves on, which only changes
  what new accounts record. Nobody is asked to accept again.
- Docs: `getting-started.md` gets a Libre section, `CLAUDE.md` gets the `libre.py` entry, and
  `docs/api.md` the two endpoints.

### App

- `components/connections/`: a `LibreCard` with the guide, the sign-in form, the light and
  Disconnect, used on the Connections screen and in the walkthrough's data source step.
- The Android and iPhone end-to-end tests are unchanged unless a title they match moves.

### Tests

- Collector tests against a fake HTTP client with made-up responses: sign-in, region redirect, terms
  step, no connection, two connections, wrong password, the version and account-id headers sent,
  UTC to local conversion across a DST change, low and high flags, repeats ignored, renewed ticket
  saved, expired ticket marks the failure, password not in any saved value or log.
- Jobs: `sync_libre` runs only users with a token and continues after one fails.
- API and web: connect, disconnect, errors, and that one user's token never syncs another's data.
- App: the card in its states, light and dark.

## Left to the builder

- Exact HTTP library (the project's existing one) and how the fake client is injected.
- Exact wording of messages, within the style rules.
- Whether the current reading and the graph are stored in one pass or two.
