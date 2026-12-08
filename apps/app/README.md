# healthsync app

The healthsync app for iOS, Android and the web, from one codebase. It is an Expo app (React Native, TypeScript, Expo Router) that talks to a healthsync server through the JSON API described in [`docs/api.md`](../../docs/api.md) and [`apps/api/openapi.json`](../api/openapi.json).

Published by Green Mountain Systems AI Inc.

## What is here

```
app.config.ts           name, slug, scheme (healthsync), bundle and package ids, API URL
src/app/                routes (Expo Router). Every file is a screen; _layout files are navigators
  +native-intent.tsx    a CSV or PDF sent from another app goes to Upload, to be confirmed there
  _layout.tsx           sign-in guard. Signed out sees welcome and the legal pages, signed in sees (tabs)
  (tabs)/               Home, Charts, Meals, Doses, Connections, Profile, Admin, Readout, Upload, More
  auth/callback.tsx     where sign-in returns (healthsync://auth/callback, or /auth/callback on web)
  oura/callback.tsx     where connecting Oura returns (healthsync://oura/callback)
src/screens/            the screens themselves
src/api/                generated types (schema.ts), the typed client, useApi
src/auth/               OAuth sign-in with PKCE, token storage, refresh and sign-out
src/components/ui/      the design system (Card, StatusLight, Tile, SectionHeader, Button, ...)
src/charts/             draws the server's chart specs as SVG, like the website's charts.js
src/navigation/tabs.ts  which tabs show, and the rule that only owners and admins see Admin
src/theme/              light and dark palettes from the website, type sizes, spacing
src/lib/upload.ts       POST /api/v1/uploads with progress
src/lib/incomingFile.ts the file another app sent, waiting for the person to confirm it
plugins/                config plugin that hands Android Share to the app like Open with
```

## Run it

Install once.

```bash
cd apps/app
npm ci
```

You need a healthsync server to sign in to. The app uses `http://localhost:8080` unless told otherwise.

For a local server, run `healthsync web` (the API, port 8080) and `healthsync mcp` (the sign-in and token endpoints, port 8081) from the repository root, as in [`docs/development.md`](../../docs/development.md). In production Caddy puts both on one origin. Locally they are on different ports, and `GET /api/v1/auth/config` names `{PUBLIC_URL}/authorize` and `{PUBLIC_URL}/token`, so start both with the sign-in server's address as the public URL.

```bash
export HEALTHSYNC_PUBLIC_URL=http://localhost:8081
healthsync web &
healthsync mcp --port 8081
```

### On the web

```bash
npm run web            # http://localhost:8090
```

The dev server runs on port 8090 because 8081, Metro's usual port, is the MCP server's. The API answers cross-origin requests from `http://localhost` on any port in development, and sign-in returns to `http://localhost:8090/auth/callback`, which the server allows.

### On a phone

The app uses native modules (secure storage, the auth session browser), so a development build is the reliable way to run it on a phone.

```bash
npx expo run:ios       # or run:android, needs Xcode or Android Studio
# or build in the cloud
npx eas-cli@latest build --profile development --platform ios
```

Then `npm start` and open the project from the development build.

Expo Go also works for a quick look. Sign-in then returns to an `exp://` address, so the server has to allow it while you develop.

```bash
HEALTHSYNC_APP_ALLOWED_REDIRECTS=healthsync://auth/callback,exp://,http://localhost,http://127.0.0.1
```

Leave `exp://` out in production.

A phone cannot reach `localhost` on your computer. Point the app at your computer's address on the local network instead, for example:

```bash
EXPO_PUBLIC_API_URL=http://192.168.1.20:8080 npm start
```

### Pointing at another server

`EXPO_PUBLIC_API_URL` sets the server for any platform. It is read when the bundle is built, so restart the dev server after changing it. Never commit a real hostname; set it in your shell or in an untracked `.env` file. A production web build with no URL set uses its own origin, because the server will serve it. To try an exported build against a local server, export with the URL set: `EXPO_PUBLIC_API_URL=http://localhost:8080 npx expo export --platform web`.

## Checks

```bash
npm run typecheck      # tsc --noEmit
npm run lint           # ESLint with Prettier, no warnings allowed
npm test               # Jest with jest-expo and React Native Testing Library
npm run api:check      # fails when src/api/schema.ts is stale
npm run export:web     # expo export --platform web, into dist/
```

CI runs all of these in the `app` job.

## API types

`src/api/schema.ts` is generated from `apps/api/openapi.json` with openapi-typescript. When the server's API changes, run `healthsync openapi` at the repository root, then:

```bash
npm run api:types
```

Commit both files. `npm run api:check` (and CI) fails when they disagree.

## Charts

The Charts screen (Glucose, Body and fitness, Labs) and the top of the Meals screen draw the chart specs from `GET /api/v1/charts/{tab}`, the same ones `src/healthsync/charts.py` builds for the website. `src/charts/` is a port of the website's `charts.js` to react-native-svg: line charts (zones, bands, shaded spans, reference lines, calculated points, end labels), horizontal bars, dumbbells, scatter plots with a trend line, tiles, section headings and tables. Each card has its source line and a "Show the numbers" table. Press and drag on a chart for a crosshair and tooltip; on the web, hovering works too. Colours come from `charts.css`, with separate light and dark steps.

The tests render fixtures in `src/charts/__fixtures__/`, which are `charts.build` output for made-up data. After changing `charts.py`, regenerate them from the repository root.

```bash
python -m tests.app_chart_fixtures
```

`tests/test_app_chart_fixtures.py` fails when the committed fixtures and `charts.build` differ in shape.

## Sign-in

OAuth 2.1, authorization code with PKCE (S256), as the public client `healthsync-app`. The settings come from `GET /api/v1/auth/config`. Tokens are kept in the keychain or keystore (expo-secure-store) on phones, and in memory plus sessionStorage on the web. Refresh tokens rotate, so a refresh runs once at a time and its tokens are saved before use. A request that gets 401 refreshes once and retries; if that fails the app signs out. Sign-out calls `POST /api/v1/auth/revoke`.

## Uploads and files from other apps

The Upload screen sends a Clarity CSV or PDF, or a lab results CSV, to `POST /api/v1/uploads`, the same import as the website's Upload page. It shows progress, the server's answer (including a file imported before) and the refreshed history.

Other apps can send a CSV or PDF to healthsync. The file opens the Upload screen and waits there; nothing is uploaded until the person taps Upload.

- **iOS.** `ios.infoPlist` in `app.config.ts` declares CSV (`public.comma-separated-values-text`) and PDF (`com.adobe.pdf`) document types, with `LSSupportsOpeningDocumentsInPlace` false. Files, Mail and Drive then offer healthsync in their share sheet or Open in menu. iOS copies the file into the app's `Documents/Inbox`, and the app deletes that copy once it is uploaded or put aside.
- **Android.** `android.intentFilters` takes `ACTION_VIEW` (Open with) and `ACTION_SEND` (Share) for `text/csv`, `text/comma-separated-values` and `application/pdf`. Open with puts the file's `content://` address in the intent's data, which Expo Router passes to `src/app/+native-intent.tsx`. Share puts it in `EXTRA_STREAM`, which React Native's Linking never reads, so `plugins/with-shared-files.js` turns a shared file into the same view intent in `MainActivity`.
- **Web.** Choose file opens the browser's file picker, and a file can be dragged onto the upload area.

These need a development build (`npx expo run:ios` or `run:android`, or an EAS build), because Expo Go cannot declare document types or intent filters. After changing them, run `npx expo prebuild --clean` or rebuild.

## Dose reminders

`src/notifications/` schedules local notifications with expo-notifications (the `expo-notifications` plugin is in `app.config.ts`). No push token is requested and no push service is used. `reminders.ts` turns the reminder plan in `GET /api/v1/doses/status` into dated notifications with identifiers starting `dose-`, cancels only those, and schedules them again. `useDoseReminders` in the tabs layout does this when the app starts and each time it comes to the front, and opens Doses when a reminder is tapped; the Doses screen does it after logging a dose or changing a schedule. On Android the notifications go to the channel "Dose reminders". Permission is asked only after the Doses screen explains why, and More shows its state with a link to the system settings. `notifier.web.ts` stands in on the web, where reminders are not available.

The countdown text ("Last dose 3 days 4 hours ago", "Next dose in 2 days 20 hours, Sunday 8:00 am") is worked out in `src/lib/countdown.ts` from the seconds the server sent plus the time gone by, so it never depends on the phone's time zone.

## Left for later tasks

- Apple Health and Health Connect, push notifications from the server and store release are separate tasks.
