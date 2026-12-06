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
| `GET /me` | The account and profile |
| `PATCH /me` | Change name, sex, birth date, height, time zone, medications or drug aliases |
| `GET /timezones` | Time zones the profile accepts, the common ones first |
| `POST /me/password` | Change the password |
| `PUT /me/api-key` | Save an Anthropic API key, checked with Anthropic first |
| `GET /me/export` | Download everything as a zip |
| `POST /me/delete` | Delete the account and all its data, with email and password |

### Sign-up and password reset (no token needed)

| Method and path | What it does |
|---|---|
| `GET /invites/{token}` | Check an invite link |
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
| `GET /readout?days=90` | The visit readout for a clinician (7 to 730 days) |
| `GET /daily-summary?day=` | Everything for one day |

### Health data

| Method and path | What it does |
|---|---|
| `GET /glucose/summary` | CGM summary for a date range (default 14 days) |
| `GET /glucose/trend?period=week` | Stats per day or week (default 90 days) |
| `GET /glucose/by-hour` | Percentiles by hour of day (default 30 days) |
| `GET /meals?sort=time` | Meals with glucose response and estimated nutrition |
| `GET /meals/trends?period=week` | Eating and meal responses per day, week or month |
| `GET /sleep` | Sleep and recovery per night |
| `GET /activity` | Steps, calories, stress and resting heart rate per day |
| `GET /workouts` | Workouts from Oura and Garmin |
| `GET /body` | Weight, body composition and fitness |
| `GET /blood-pressure` | Blood pressure readings |
| `POST /blood-pressure` | Add readings, with `dry_run` |
| `GET /doses` | Logged doses, newest first |
| `POST /doses` | Log a dose. A second dose of the same drug within 6 hours comes back with `duplicate: true` |
| `GET /labs?analyte=` | Lab results |
| `POST /labs` | Add lab results, with `dry_run` |
| `GET /labs/guide` | The lab extraction prompt, as Markdown |

Date ranges take `start` and `end` (`YYYY-MM-DD`). Without them each endpoint uses the same default period as the matching Claude tool.

### Uploads

| Method and path | What it does |
|---|---|
| `GET /uploads?limit=20` | Upload history, failures included, with the kinds of file accepted |
| `POST /uploads` | Upload a Clarity CSV or PDF, or a lab results CSV (`file`, and `kind` or `auto`) |

Uploads run the same import as the website's Upload page, including the type check, the upload log and meal grouping. Files are limited to 100 MB.

### Connections

| Method and path | What it does |
|---|---|
| `GET /connections` | Oura, Garmin and Garmin blood pressure status with lights, and whether Claude is connected |
| `POST /connections/oura/start` | A URL to open in an in-app browser to connect Oura |
| `POST /connections/oura/finish` | Finish connecting Oura with the `code` and `state` the app received |
| `PUT /connections/garmin/key` | Save the Garmin personal API key |
| `POST /connections/garmin-bp/start` | Sign in to Garmin Connect for blood pressure |
| `POST /connections/garmin-bp/code` | Finish with the one-time code Garmin sent |
| `POST /connections/garmin-bp/cancel` | Cancel a sign-in waiting for its code |
| `DELETE /connections/garmin-bp` | Sign out of Garmin Connect |

Connecting Oura from the app takes three steps, so only the person who started it can finish it.

1. `POST /connections/oura/start` returns Oura's sign-in URL. The server remembers which account and sign-in session asked, for 15 minutes.
2. The app opens the URL in an auth session that returns to `healthsync://oura/callback`. After the person approves, Oura sends the browser to the server, which stores nothing and sends it on to `healthsync://oura/callback?code=...&state=...` (with a "Return to the app" page in case the browser does not follow).
3. The app sends `code` and `state` to `POST /connections/oura/finish` with its own token. The server checks that the state is unexpired, unused and was started by this same session, uses it up, and only then exchanges the code.

So a link passed to someone else cannot connect their Oura account to the starter's account. The scheme is the app's own, taken from the first custom-scheme entry in `APP_ALLOWED_REDIRECTS`. The website's Connections page keeps its own flow, finished by the signed-in browser.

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
| `POST /admin/users/{id}/reset-link` | Create a password reset link, emailed when possible |

## Changing the API

Endpoints live in `src/healthsync/web/api.py`, declared with `@endpoint`, which also feeds the OpenAPI document. Build responses from `queries.py`, `accounts.py`, `charts.py` and `connections.py`, never with new logic in the endpoint. After a change, run `healthsync openapi` to rewrite `apps/api/openapi.json` and commit it. A test fails when the two differ, and in tests every response is checked against its declared model.

In development the API answers cross-origin requests from `http://localhost` and `http://127.0.0.1` on any port, so the app's web build can run on its own dev server. In production the web build is served from the same origin.
