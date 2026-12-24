---
title: App API
nav_order: 8.5
---

# App API

The healthsync app (iOS, Android and web) talks to the server through a JSON API at `/api/v1`. It covers everything the website does, so the app's web build can replace the server-drawn pages. The full description is an OpenAPI 3.1 document, served at `/api/v1/openapi.json` and committed as [`apps/api/openapi.json`](https://github.com/mobtownlabs/healthsync/blob/main/apps/api/openapi.json), from which the app generates its typed client.

## Signing in

The app signs in with OAuth 2.1, the authorization code flow with PKCE, through the same OAuth server Claude uses. `GET /api/v1/auth/config` returns every value below for the server it is asked.

| Setting | Value |
|---|---|
| Client id | `healthsync-app`, a built-in public client with no secret |
| Authorize | `{PUBLIC_URL}/authorize` |
| Token and refresh | `{PUBLIC_URL}/token` |
| Sign out | `POST /api/v1/auth/revoke`, or the standard `{PUBLIC_URL}/revoke` |
| PKCE | Required, `S256` only |
| Scope | `health` |
| Resource | `{PUBLIC_URL}/api/v1` (sent or not, the app's tokens are always for this) |
| Redirect URIs | `healthsync://auth/callback`, `{PUBLIC_URL}/auth/callback` for the web build, and `http://localhost` or `http://127.0.0.1` on any port for development |

The steps are the usual ones.

1. Open `/authorize?response_type=code&client_id=healthsync-app&redirect_uri=...&code_challenge=...&code_challenge_method=S256&state=...&scope=health` in the system browser (for example with `expo-auth-session`).
2. The server shows its sign-in page, titled "Sign in to the healthsync app". The person signs in with their healthsync email and password.
3. The browser returns to the redirect URI with `code` and `state`.
4. `POST /token` with `grant_type=authorization_code`, the code, the redirect URI, `client_id=healthsync-app` and the PKCE `code_verifier`. The answer has an access token (valid 1 hour) and a refresh token (valid 30 days).
5. Call the API with `Authorization: Bearer <access token>`.
6. When the access token expires, `POST /token` with `grant_type=refresh_token`. Refresh tokens rotate, so store the new one each time. The old one stops working.
7. To sign out, `POST /api/v1/auth/revoke` with the access token. That ends this session only. Other devices stay signed in.

The redirect URIs come from the `APP_ALLOWED_REDIRECTS` setting (comma-separated), plus `{PUBLIC_URL}/auth/callback`, which is always allowed. Its default is `healthsync://auth/callback,http://localhost,http://127.0.0.1`. To sign in from Expo Go during development, add `exp://` on a development server, which allows any `exp://` address.

```bash
HEALTHSYNC_APP_ALLOWED_REDIRECTS=healthsync://auth/callback,exp://,http://localhost,http://127.0.0.1
```

Leave `exp://` out in production.

### What a token can open

Each token is issued for one resource and is refused everywhere else.

- The app's tokens open `/api/v1` and nothing else. `/mcp` refuses them.
- Claude's connector tokens open `/mcp` and nothing else. `/api/v1` refuses them. Only the `healthsync-app` client can ask for the API, and the app cannot ask for `/mcp`.
- A token that is missing, expired, revoked, issued to another client or for another resource gets `401` with `WWW-Authenticate: Bearer`.

Every request runs as the token's user, so each person only ever sees and changes their own data. The API never reads the website's cookie, so it needs no CSRF token. Changing the password ends the person's other app sessions (the one making the change stays signed in). A password reset or deleting the account ends every session, Claude's included.

## Requests and errors

Bodies are JSON (`Content-Type: application/json`), except file uploads, which are `multipart/form-data`. Dates are `YYYY-MM-DD` and times are local ISO times such as `2026-12-05T08:00`, in the person's time zone. Unknown fields and query parameters are refused, so typos show up.

Every error has the same shape.

```json
{"error": {"code": "invalid_request", "message": "sex: Input should be '', 'female' or 'male'"}}
```

The message is a sentence that can be shown to the person. Codes include `unauthorized` (401), `forbidden` (403, when the account may not do this, such as a member calling an admin endpoint or an admin acting on an owner), `not_found` (404), `expired` (410, an invite or reset link), `too_large` (413), `invalid_request` and `invalid` (400).

## Endpoints

All paths start with `/api/v1`. The OpenAPI document has every field.

### Account

| Method and path | What it does |
|---|---|
| `GET /auth/config` | OAuth settings for signing in (no token needed) |
| `POST /auth/revoke` | Sign out this session |
| `GET /me` | The account and profile, with `setup_done` |
| `GET /setup` | The first sign-in checklist, four steps (`profile`, `source`, `phone`, `claude`) each done from what is stored, and whether the walkthrough is `done` and its Home card `card_hidden` |
| `POST /setup` | `{"done": true}` records the walkthrough as finished or skipped, `{"card_hidden": true}` hides the Home card. Both only set, never clear |
| `PATCH /me` | Change name, sex, birth date, height, time zone, medications or drug aliases |
| `GET /timezones` | Time zones the profile accepts, the common ones first |
| `POST /me/password` | Change the password |
| `PUT /me/api-key` | No longer used. Always 400 `not_needed`, for app builds before 0.9 |
| `GET /me/export` | Download everything as a zip |
| `POST /me/delete` | Delete the account and all its data, with email and password |
| `POST /passkeys/session` | `{url, expires_in}`, a link to the website's Passkeys page for this account. Open it at once in the browser sheet the app signs in with. It works once, for 120 seconds, and starts a web session that reaches only the Passkeys page and ends after 15 minutes, or sooner when the person's other sessions end. The page asks for the password or a passkey before adding or removing a passkey or turning password sign-in off. The page's Back to the app link opens `healthsync://passkeys/done` |

### Sign-up and password reset (no token needed)

| Method and path | What it does |
|---|---|
| `GET /invites/{token}` | Check an invite link. Accounts without an invite are created on the `/signup` page, which the app opens with `prompt=create` on `/authorize` |
| `POST /invites/{token}/accept` | Create the account, then sign in as usual |
| `POST /password/forgot` | Email a reset link, when email is set up |
| `GET /password/reset/{token}` | Check a reset link |
| `POST /password/reset/{token}` | Choose a new password |
| `GET /legal` | Disclaimer, Terms of Use and Privacy Policy |

### Home, charts and readout

| Method and path | What it does |
|---|---|
| `GET /dashboard` | What the home page shows, sync lights, glucose freshness and the last 7 days, recent uploads and doses, and the next sync |
| `GET /charts` | The chart tabs |
| `GET /charts/{tab}` | One tab's chart specs (`glucose`, `meals`, `body`, `labs`), the same the website draws |
| `GET /recent?window=today` | The recent view, `today`, `3d` or `7d`. Four cards (glucose, sleep, activity, meals), each with cells for today, 3, 7 and 30 days (the usual), a verdict against the usual, a footnote and a sparkline series, plus a one sentence summary and a warning when a source has failed or gone quiet |
| `GET /timeline?start=&end=` | What the zoomable timeline draws between two local times (YYYY-MM-DDTHH:MM, at most 31 calendar days, 400 otherwise). Glucose, phone heart rate, steps, meals, workouts and sleep nights (hours, with deep and REM hours when the source recorded stages). Up to 3 days gives every reading (`raw`), longer spans hourly means with lowest and highest (`hour`), steps per day |
| `GET /readout?days=90` | The visit readout for a clinician (7 to 730 days) |
| `GET /daily-summary?day=` | Everything for one day |

### Visit reports

| Method and path | What it does |
|---|---|
| `GET /visit-reports` | The person's reports, the latest visit first |
| `POST /visit-reports` | Make a report |
| `GET /visit-reports/{id}` | One report with its content, the same text and tables as the PDF |
| `PATCH /visit-reports/{id}` | Change a report. Send only the fields to change |
| `DELETE /visit-reports/{id}` | Delete a report. Health data is kept |
| `GET /visit-reports/{id}/pdf` | Download the report as a PDF |

A visit report is a PDF for a clinician. `visit_kind` and `visit_date` are required. `days` is the period, 7 to 365 (default 90), ending on the day of the visit, or today when the visit is still ahead. `questions` are `{"topic", "text"}`, grouped by topic. `symptoms` and `goals` are free text, and `labs_to_request` is a list. `summary` (an opening paragraph) and `findings` (`{"section", "text"}`) are optional added text, usually from Claude. They are shown as given and marked as added. All of it is plain text with length limits, listed in the OpenAPI document.

The server stores only these inputs. It writes the report from the current data each time it is read or downloaded, with fixed rules and no call to any other service, and never stores the PDF. The website, the app and Claude all get the same file. In `content`, a chart comes as its title, subtitle and note, and the drawing is only in the PDF. A person can keep up to 200 reports.

### Health data

| Method and path | What it does |
|---|---|
| `GET /glucose/summary` | CGM summary for a date range (default 14 days) |
| `GET /glucose/trend?period=week` | Stats per day or week (default 90 days) |
| `GET /glucose/by-hour` | Percentiles by hour of day (default 30 days) |
| `GET /meals?sort=time` | Meals with glucose response and estimated nutrition. `without_glucose=true` also lists meals with no readings around them. `logged_here` marks the ones that can be changed |
| `POST /meals` | Log a meal (`description`, and optionally `when` and `carbs_g`) |
| `POST /meals/describe-photo` | Suggest a description from a photo of a meal. Nothing is saved |
| `GET /meals/saved` | Meals logged before, to log again, and `POST /meals/saved/hide` or `unhide` |
| `PATCH /meals/{id}` | Change a meal logged in healthsync. Send only the fields to change |
| `DELETE /meals/{id}` | Delete a meal logged in healthsync |
| `POST /meals/estimate` | Price meals, or the foods given for them, before saving. Nothing is saved |
| `POST /meals/read-text` | Read meals and their times from a sentence. Nothing is saved |
| `GET /meals/days` | Calories, carbs, protein, fat and fiber for each day with a meal (default 30 days) |
| `GET /meals/trends?period=week` | Eating and meal responses per day, week or month |
| `GET /sleep` | Sleep and recovery per night |
| `GET /activity` | Steps, calories, stress and resting heart rate per day |
| `GET /workouts` | Workouts from Oura and Garmin |
| `GET /body` | Weight, body composition and fitness |
| `GET /blood-pressure` | Blood pressure readings |
| `POST /blood-pressure` | Add readings, with `dry_run` |
| `GET /doses` | Logged doses, newest first |
| `POST /doses` | Log a dose. Send `timezone` (such as `Asia/Tokyo`) when the phone is away from the profile's zone, and a local `when` is saved at the same moment on the profile's clock. A second dose of the same drug within 6 hours comes back with `duplicate: true` |
| `GET /doses/status` | For each active schedule, the last dose, next due time, state, seconds since and until, and the reminder plan |
| `GET /schedules` | Medication schedules, paused ones included |
| `POST /schedules` | Add a schedule (one per drug) |
| `PATCH /schedules/{id}` | Change a schedule. Send only the fields to change |
| `DELETE /schedules/{id}` | Delete a schedule. Logged doses are kept |
| `GET /schedules/suggestions` | Schedules suggested from the dose history |
| `GET /labs?analyte=` | Lab results |
| `POST /labs` | Add lab results, with `dry_run` |
| `GET /labs/guide` | The lab extraction prompt, as Markdown |

### Logged meals

`POST /meals` takes a `description` of up to 500 characters, `when` in local time (default now in the person's time zone, at most a day ahead) and `carbs_g` from 0 to 500. The meal is saved first. Then its foods, groups and nutrition are worked out with Claude, which can take some seconds. If meal help is off, over its daily limit, or Claude cannot be reached, the meal is still saved, and `message` says so. A second meal within 2 minutes of one already logged comes back with `duplicate: true` and is not added.

A phone in another time zone sends `timezone`, its IANA name such as `Asia/Tokyo`, with `POST /meals`, `PATCH /meals/{id}` and `POST /meals/read-text`. `when` is then a time on the phone's clock, and the meal is saved at the same moment on the clock of the person's profile, so it lines up with their glucose. `read-text` counts today and yesterday in that zone and gives its times on the phone's clock, ready to send back with the same `timezone`. Without it, times are on the profile's clock. An unknown zone is refused with 400.

Each meal keeps its estimate in `est_kcal`, `est_carbs_g`, `est_protein_g`, `est_fat_g` and `est_fiber_g`, and food by food in `est_foods`, with the amount that was assumed. The meal's numbers are the sums of its foods. Meals estimated before 0.4.0 have an empty `est_foods`. The answer to `POST /meals` also has `day`, what that day's meals add up to, as `GET /meals/days` gives it. Totals are added up from the meals on every request, so they follow every change. Carbs use the counted grams when there are any, and `without_estimate` says how many meals the totals leave out. When saving several meals at once, send `more_to_come: true` with all but the last, so they are worked out together.

`POST /meals/read-text` takes `{"text": "eggs and toast at 8, then a latte at 10"}`, up to 1000 characters, and answers with `meals`, each a `description`, `when`, `time_sure`, `day_said` and `carbs_g`. Claude reads it and is sent only the text. The server works out the dates and takes the latest time that has passed. `when` is null when the text names no time, `time_sure` is false when it is a guess, and `day_said` is true when the text names the day or a date such as December 16th. Show the meals for the person to check, then save each with `POST /meals`. Nothing is stored or logged. It fails with the same codes as a photo, except `read_failed` in place of `describe_failed`, and is limited to 60 a day.

`POST /meals/estimate` takes `{"meals": [{"description": "Toast and a latte", "carbs_g": 40, "foods": [{"food": "Toast", "amount": "2 slices"}]}]}`, from 1 to 10 meals. `carbs_g` and `foods` are optional. With `foods` (at most 12, names up to 100 characters and amounts up to 60) Claude prices exactly those foods and amounts, otherwise it chooses them. When foods are given, the answer must list as many foods, or that meal gets no estimate. The answer has `meals` in the same order, each with `foods` (as in `est_foods`) and `totals` (`kcal`, `carbs_g`, `protein_g`, `fat_g`, `fiber_g`, the sums of the foods to 0.1). A meal Claude gave no usable foods for has empty `foods` and null `totals`, so show it without numbers. Show the foods for the person to check, then save with `POST /meals`. It stores nothing, logs no meal text, and is limited to 200 requests a day. It fails with `too_many` (429), `unavailable` (503), `estimate_failed` (502) and `timeout` (504), as read-text does.

`POST /meals` and `PATCH /meals/{id}` also take `foods`, the estimate the person approved, as a list of `{food, amount, kcal, carbs_g, protein_g, fat_g, fiber_g}`. It is stored as the meal's `est_foods` with their sums in the `est_` columns, and Claude is not asked to price the meal, only to tag its foods. A `PATCH` with only `foods` replaces the estimate and keeps the words. The list is checked like Claude's own estimates, 1 to 12 foods with no negative numbers and sums a real meal could have. If it is wrong the answer is 400 starting "Check the foods", and nothing is saved or changed.

`GET /meals/saved` lists meals logged here (from the app, the website or Claude) with approved foods in the last 90 days, so a meal had before can be logged again without typing, a photo or an estimate. Logs with the same foods and amounts, compared without case or extra spaces, are one entry with a `count`, and each entry's `group` is the meal time most of its logs fall in: `breakfast` before 10:30, `lunch` until 14:30, `dinner` from 17:00 to 21:30, and `snack` otherwise. `group_now` is the meal time it is now on the profile's clock. `meals` lists the most logged first, at most 20 for each meal time, and `hidden` lists the ones the person asked not to see. Each entry has a `key`, the latest log's `meal_id`, `description`, `foods` and `kcal`, and `last_logged`. To log one again, show its foods in the check and send `POST /meals` with them and `from_meal` set to `meal_id`. When the foods are the same (amounts may differ) the new meal reuses the earlier one's food tags, so with an approved estimate it makes no Claude call. `POST /meals/saved/hide` and `POST /meals/saved/unhide` take `{"key": ...}` and answer with the list after the change. A hidden meal stays hidden when it is logged again.

The same meal may also arrive from Dexcom Clarity, before or after it is logged. The two become one meal when they are within 2 minutes of each other, or within 30 minutes with descriptions that clearly overlap or with one that has none. The meal keeps the logged time, the logged carb count (Clarity's fills a blank) and the description that names more foods. Uploading the same export again changes nothing. After you change a meal, later uploads leave it as it is. Two meals logged in the same place are never combined beyond the 2 minute rule, so a snack and a meal 20 minutes apart both stay.

`POST /meals/describe-photo` takes `{"image": "<base64>"}`, a JPEG, PNG or WebP of up to 5 MB and 25 megapixels, judged by its content. Claude describes it, and the answer is `description` (up to 300 characters) and `note`, a short question about something unclear or null. It never includes carbs or nutrition, and it describes each food as served, so a photo taken after the first bites is not priced as a smaller portion. Words such as "partly eaten" or "a few bites taken" are removed; amounts such as "half a bagel" stay. Show both in a form and save with `POST /meals` once the person has checked them. The photo and the answer are not stored or logged, and location and other metadata are removed before the photo is sent. The body is JSON because a form upload of this size would be written to a temporary file.

When it cannot help, `code` is one of these, and `message` can be shown as it is.

| Status | `code` | Why |
|---|---|---|
| 400 | `invalid_image` | Not a JPEG, PNG or WebP that can be read |
| 400 | `no_food` | No food could be seen |
| 503 | `unavailable` | Meal help is off on this server, the server's key was refused, or the server's daily limit is reached |
| 413 | `too_large` | Over the size limit |
| 429 | `too_many` | Over 30 photos today for this person |
| 502 | `describe_failed` | Anthropic could not be reached, or Claude gave no usable answer |
| 504 | `timeout` | No answer within about 60 seconds |

Only meals logged in healthsync (`source` is `web`, `app` or `mcp`) can be changed or deleted. For one that came from a Clarity upload the answer is 400. Deleting a meal that Clarity also has leaves it in your Clarity export, so uploading that export again brings it back.

### Dose schedules and reminders

A schedule repeats `daily`, `every_n_days` (with `every_n_days`) or `weekly` (with `weekday`, 0 is Monday and 6 is Sunday), at `time_of_day` (`HH:MM`) in the person's time zone. The drug name is stored the way doses are, so a brand and its generic match, and there is one schedule per drug.

The next due time counts from the last logged dose. A dose counts for the scheduled time nearest to it, so for a Sunday schedule a dose on Saturday or Monday both count for that Sunday, and the next is due a week later. A dose more than half a period away counts for the other side, so a weekly dose taken on Thursday makes the Sunday after next due. With no dose yet, the next scheduled time is due. Times are worked out on the wall clock, then placed in the time zone, so 8:00 stays 8:00 across a daylight saving change; `seconds_until_next` and `seconds_since_last` are real elapsed time. A time that a spring-forward change skips moves to the time it reads after the change.

`state` is `ok`, `due` from an hour before the due time until two hours after, then `overdue`. A missed dose stays due at its missed time (it does not skip ahead).

Each status row has `reminders`, the notifications for the app to schedule: one per heads-up in `remind_before` (minutes before), one at the due time and one nudge `overdue_after_hours` after it (null for none). Later doses within 7 days are included as if taken on time, without overdue nudges, so a daily reminder keeps working when the app is not opened for a few days. `at` carries its UTC offset. `title` is "Dose reminder" and `body` names the drug only when `show_name` is true ("Your dose is due in 1 hour." or "Your examplemed dose is due."). The app cancels only its own dose notifications (identifiers starting `dose-`) and schedules the plan again whenever it opens, a dose is logged or a schedule changes.

`GET /schedules/suggestions` suggests a schedule for a drug with at least 3 doses whose gaps are regular (each within 25 percent of the median gap): daily, weekly on the most common weekday, or every N days, at the usual time of day and the most common dose. `scheduled` says whether the drug already has a schedule. `GET /dashboard` has `next_dose`, the active schedule due soonest, or null.

Date ranges take `start` and `end` (`YYYY-MM-DD`). Without them each endpoint uses the same default period as the matching Claude tool.

### Uploads

| Method and path | What it does |
|---|---|
| `GET /uploads?limit=20` | Upload history, failures included, with the kinds of file accepted |
| `POST /uploads` | Upload a Clarity CSV or PDF, or a lab results CSV (`file`, and `kind` or `auto`) |

Uploads run the same import as the website's Upload page, including the type check, the upload log and meal grouping. Files are limited to 100 MB.

### Health data from the phone

| Method and path | What it does |
|---|---|
| `POST /ingest` | Send a batch of samples from Apple Health or Health Connect |

See [Sending phone health data](#sending-phone-health-data) below for the payload, types, units and rules.

### Connections

| Method and path | What it does |
|---|---|
| `GET /connections` | Oura, Garmin, Garmin blood pressure, FreeStyle Libre, Strava when `strava_available` is true, and Apple Health or Health Connect once the app has sent data, with lights, and whether Claude is connected |
| `POST /connections/oura/start` | A URL to open in an in-app browser to connect Oura |
| `POST /connections/oura/finish` | Finish connecting Oura with the `code` and `state` the app received |
| `POST /connections/strava/start` | A URL to open in an in-app browser to connect Strava. 403 unless `strava_available` |
| `POST /connections/strava/finish` | Finish connecting Strava with the `code` and `state` the app received |
| `DELETE /connections/strava` | Disconnect Strava and remove its workouts from healthsync |
| `PUT /connections/garmin/key` | Save the Garmin personal API key |
| `POST /connections/garmin-bp/start` | Sign in to Garmin Connect for blood pressure |
| `POST /connections/garmin-bp/code` | Finish with the one-time code Garmin sent |
| `POST /connections/garmin-bp/cancel` | Cancel a sign-in waiting for its code |
| `DELETE /connections/garmin-bp` | Sign out of Garmin Connect |
| `POST /connections/libre/start` | Connect FreeStyle Libre with a LibreLinkUp `email` and `password`. The password goes to Abbott once and is never stored. 400 `libre_login_failed` with a message to show |
| `DELETE /connections/libre` | Disconnect FreeStyle Libre. Readings already stored stay |

Connecting Oura from the app takes three steps, so only the person who started it can finish it.

1. `POST /connections/oura/start` returns Oura's sign-in URL. The server remembers which account and sign-in session asked, for 15 minutes.
2. The app opens the URL in an auth session that returns to `healthsync://oura/callback`. After the person approves, Oura sends the browser to the server, which stores nothing and sends it on to `healthsync://oura/callback?code=...&state=...` (with a "Return to the app" page in case the browser does not follow).
3. The app sends `code` and `state` to `POST /connections/oura/finish` with its own token. The server checks that the state is unexpired, unused and was started by this same session, uses it up, and only then exchanges the code.

So a link passed to someone else cannot connect their Oura account to the starter's account. The scheme is the app's own, taken from the first custom-scheme entry in `APP_ALLOWED_REDIRECTS`. The website's Connections page keeps its own flow, finished by the signed-in browser.

Strava works the same way, returning to `healthsync://strava/callback`. `strava_available` in `GET /connections` is false until the server has a Strava client id, and then true only for owners and admins until the server setting `STRAVA_OPEN` is turned on. While it is false, `connected` has no `strava` entry unless the person has a Strava token (then it is present, so they can disconnect), and `start` and `finish` answer 403. `DELETE` always works for a token holder, even when Strava is not available. If Strava refuses the code (the person said no, or this Strava app is at its limit of connected athletes), `finish` answers 400 `invalid_state` with the message `Strava did not connect. Try again, or check that this Strava app may connect more athletes.` The website shows the same message on the Connections page. Disconnecting deletes the token and every Strava workout of the account, even when Strava cannot be told.

FreeStyle Libre signs in to LibreLinkUp, Abbott's app for caregivers, through an API Abbott has not published. The LibreLinkUp account must follow exactly one person, checked at sign-in and on every sync. The server then pulls every 5 minutes (LibreLinkUp keeps only the last 12 hours), and its light turns amber after an hour without a successful sync.

### Admin (owners and admins)

| Method and path | What it does |
|---|---|
| `GET /admin/users` | Every account, with its role, whether it is dormant and what the signed-in admin may do to it |
| `PUT /admin/users/{id}/role` | Change a role (owners only, there is always an active owner) |
| `POST /admin/users/{id}/dormant` | Make an account dormant. It cannot sign in, sync or use Claude, and its data is kept |
| `POST /admin/users/{id}/reactivate` | Reactivate a dormant account |
| `POST /admin/users/{id}/delete` | Delete another account and its data, with its email typed to confirm |
| `GET /admin/events` | The account log |
| `GET /admin/invites` | Invites not yet used |
| `POST /admin/invites` | Create an invite link, emailed when possible |
| `DELETE /admin/invites/{id}` | Cancel an invite |
| `POST /admin/users/{id}/reset-link` | Create a password reset link, emailed when possible. It works once, for 1 hour when emailed and 24 hours when shown to copy |
| `POST /admin/users/{id}/passkeys/remove` | Remove all of an account's passkeys for someone locked out. Turns their password sign-in on, signs their browsers out and emails them. Passkeys are only counted (`passkeys` in `GET /admin/users`), never shown or added |
| `POST /admin/users/{id}/password-signin` | Turn an account's password sign-in back on. Their passkeys stay |

## Sending phone health data

The app reads Apple Health (HealthKit, on iPhone) or Health Connect (on Android) in the background and sends new samples to `POST /api/v1/ingest` with its usual bearer token. A batch comes from one platform.

```json
{
  "platform": "apple_health",
  "app_version": "1.2.0",
  "samples": [
    {"type": "glucose", "external_id": "5E1C0A8F-0000-4000-8000-000000000001", "start": "2026-12-05T07:30:00-05:00",
     "value": 5.6, "unit": "mmol/L", "source_app": "com.example.cgm", "device": "Example CGM"},
    {"type": "steps", "external_id": "5E1C0A8F-0000-4000-8000-000000000002", "start": "2026-12-05T09:00:00-05:00",
     "end": "2026-12-05T09:10:00-05:00", "value": 812, "unit": "count", "source_app": "com.apple.health", "device": "iPhone"},
    {"type": "blood_pressure", "external_id": "5E1C0A8F-0000-4000-8000-000000000003", "start": "2026-12-05T07:45:00-05:00",
     "values": {"systolic": 118, "diastolic": 76, "pulse": 64}, "unit": "mmHg"},
    {"type": "sleep", "external_id": "5E1C0A8F-0000-4000-8000-000000000004", "start": "2026-12-04T23:10:00-05:00",
     "end": "2026-12-05T06:40:00-05:00", "stages": [
       {"stage": "light", "start": "2026-12-04T23:10:00-05:00", "end": "2026-12-05T01:00:00-05:00"},
       {"stage": "deep", "start": "2026-12-05T01:00:00-05:00", "end": "2026-12-05T02:15:00-05:00"}]},
    {"type": "workout", "external_id": "5E1C0A8F-0000-4000-8000-000000000005", "start": "2026-12-05T17:00:00-05:00",
     "end": "2026-12-05T17:40:00-05:00", "activity": "running", "values": {"energy": 410, "distance": 6.2},
     "units": {"energy": "kcal", "distance": "km"}}
  ]
}
```

Every sample has these fields.

| Field | Meaning |
|---|---|
| `type` | One of the types below |
| `external_id` | The platform's own id, a HealthKit UUID or a Health Connect record id. Sending it again is safe |
| `start`, `end` | ISO times. `end` is needed for steps, active_energy, sleep and workout |
| `value`, `unit` | For single-value types |
| `values`, `units` | For blood pressure, workouts and nutrition. `units` gives a unit per value, otherwise `unit` applies to all |
| `stages` | Sleep stages, each with `stage`, `start` and `end` |
| `activity` | The workout type, such as `running` |
| `source_app`, `device` | The bundle id or package name that recorded it, and the device name |

### Times

Send each time with the offset in effect where it was recorded, for example `2026-12-05T07:30:00-05:00`. Health Connect records carry a zone offset, and HealthKit samples a time zone in their metadata. The server keeps that local wall-clock time, as Clarity, Oura and Garmin do. A time in UTC (ending in `Z`) is moved into the time zone set in the profile, and a time with no offset is taken as local already.

### Types and units

Units are converted on the way in, so the app can send what the platform gives it. Unit names are matched without regard to case, except `Cal`, HealthKit's food calorie, which is a kilocalorie (a lowercase `cal` is a small calorie).

| Type | Stored as | Units accepted | Plausible range |
|---|---|---|---|
| `glucose` | mg/dL | `mg/dL`, `mmol/L` | 20 to 600 |
| `steps` | count, an interval | `count`, `steps` | 0 to 100,000 per sample |
| `heart_rate` | bpm | `bpm`, `count/min`, `beats/min`, `/min` | 20 to 250 |
| `resting_heart_rate` | bpm | as above | 20 to 200 |
| `hrv_sdnn` | ms | `ms`, `s` | 1 to 500 |
| `hrv_rmssd` | ms | `ms`, `s` | 1 to 500 |
| `weight` | lb | `lb`, `kg`, `g`, `oz`, `st` | 40 to 900 lb |
| `body_fat` | % | `%` (0 to 100), `fraction` (0 to 1) | 2 to 75 % |
| `lean_mass` | lb | as weight | 20 to 450 lb |
| `spo2` | % | `%`, `fraction` | 50 to 100 % |
| `respiratory_rate` | breaths per minute | `/min`, `breaths/min`, `count/min` | 3 to 60 |
| `active_energy` | kcal, an interval | `kcal`, `Cal`, `kJ`, `J`, `cal` | 0 to 10,000 |
| `vo2max` | mL/kg/min | `mL/kg/min`, `mL/(kg*min)` | 10 to 100 |
| `dietary_energy` | kcal | as active_energy | 0 to 10,000 |
| `dietary_carbohydrate` | g | `g`, `mg`, `mcg`, `kg`, `oz` | 0 to 2,000 g |
| `dietary_protein`, `dietary_fat` | g | as carbohydrate | 0 to 1,000 g |
| `blood_pressure` | mmHg | `mmHg`, `kPa`, with `systolic`, `diastolic` and optional `pulse` (bpm) in `values` | the same checks as `POST /blood-pressure` |
| `sleep` | minutes asleep | stages `awake`, `light` (HealthKit core), `deep`, `rem`, `asleep` (unspecified), `in_bed`, `out_of_bed` | up to 24 hours |
| `workout` | minutes, kcal, metres | `energy` and `distance` in `values`, with energy and distance units | up to 24 hours |
| `nutrition` | kcal and g | `energy`, `carbohydrate`, `protein` and `fat` in `values` | 0 to 10,000 each |

Apple's HRV is SDNN and Health Connect's is RMSSD (like Oura's). They measure different things, so they are separate types and are never mixed. Only RMSSD fills the HRV charts and the home page HRV, and SDNN is kept as `hrv_sdnn_ms`.

For sleep, `asleep` minutes are the sum of the light, deep, REM and unspecified stages. A session sent without stages counts its whole length, and a session with only `in_bed` or `awake` stages counts no sleep. A sleep session belongs to the day it ends, like Oura's. A session sent again as it grows (with a new id) is fine, since one app's overlapping sessions count once, the longest kept.

Send steps and active energy as the platform's own samples, not daily totals, because a sample's id never changes. When a phone and a watch both counted the same walk, each device is totalled on its own and the larger total is used for the day.

### Limits and the answer

A batch holds at most 2,000 samples and 5 MB. A larger batch is refused whole (`400` for too many samples, `413` for too many bytes) and nothing is stored. Each sample is checked on its own, so an unknown type, a missing unit or an implausible value only rejects that sample.

```json
{"platform": "apple_health", "received": 5, "stored": 4, "duplicates": 0,
 "rejected": [{"index": 3, "external_id": "...", "type": "mindfulness", "reason": "type mindfulness is not supported"}],
 "stored_by_type": {"glucose": 1, "steps": 1, "sleep": 1, "workout": 1},
 "glucose_readings_added": 1, "blood_pressure_added": 0}
```

`duplicates` counts samples already stored (or repeated in the batch). They change nothing, so the app can re-send a batch whose answer it never got. A stored sample is never updated by a later copy with the same id. The upload log (`apple_health_app` or `health_connect_app`) keeps one row per platform and day in the person's time zone. The day's first batch with samples creates it, and later batches add their counts (batches, samples stored by type, duplicates, rejected) and move its time forward, so hourly batches never push real uploads off the list. Every batch, empty ones included, marks the platform as synced.

### Status light

Apple Health and Health Connect appear in `GET /connections`, `GET /dashboard` and the website's Connections and Home pages once the app has sent a batch from them. The light is green while batches keep arriving and turns amber when nothing has arrived for 2 days.

### Which source wins

Phone data fills gaps. When several sources have the same measure for the same day, one is used, so a day is never counted twice. Rows in the daily series (`/sleep`, `/body`, the charts, the home page and Claude's tools) say which in `source`.

| Measure | Order |
|---|---|
| Sleep, HRV, resting heart rate, blood oxygen | Oura, then Garmin, then the phone |
| Steps, VO2 max, weight and body composition | Garmin, then the phone |
| Glucose | Clarity uploads, then the phone |
| Blood pressure | Cuff (Garmin) and manual entries, then the phone |

Glucose and blood pressure are settled reading by reading as they are stored. A phone glucose reading within 2 minutes of any stored reading is skipped, and a later Clarity upload replaces phone readings within 2 minutes of its own, so Dexcom's delayed copy in Apple Health or Health Connect never doubles the CGM data and a later Clarity export neither duplicates nor loses it. A phone blood pressure reading within 5 minutes of another is skipped, and a cuff or manual reading replaces a phone one within 5 minutes. Workouts from the phone that start within 10 minutes of a Garmin or Oura workout join it (the platform is added to `sources`).

The order lives in one constant, `SOURCE_PRIORITY` in `queries.py`. A per-person override may come later.

## Changing the API

Endpoints live in `src/healthsync/web/api.py`, declared with `@endpoint`, which also feeds the OpenAPI document. Build responses from `queries.py`, `accounts.py`, `charts.py` and `connections.py`, never with new logic in the endpoint. After a change, run `healthsync openapi` to rewrite `apps/api/openapi.json` and commit it. A test fails when the two differ, and in tests every response is checked against its declared model.

In development the API answers cross-origin requests from `http://localhost` and `http://127.0.0.1` on any port, so the app's web build can run on its own dev server. In production the web build is served from the same origin.
