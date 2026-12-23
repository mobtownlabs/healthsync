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
src/lib/mealPhoto.ts    takes or chooses a photo of a meal, shrinks it and drops its metadata before it is sent
src/health/             Health Connect (Android): what is read, mapping, batching, cursors, sync, background
plugins/                config plugins. One hands Android Share, and Health Connect's privacy links, to the app,
                        the other says a camera is optional
```

## Run it

Install once.

```bash
cd apps/app
npm ci
```

You need a healthsync server to sign in to. The app uses `http://localhost:8080` unless told otherwise.

For a local server, set up the database and an account as in [`docs/development.md`](../../docs/development.md), then run this from the repository root.

```bash
python scripts/local_server.py   # http://localhost:8080
```

The API and the sign-in pages come from two servers, which Caddy joins in production. This script starts both and joins them on one address the same way, so sign-in works with nothing else to set. It is for development only. It answers only this machine, refuses to start with a real server's settings, and is not part of the production image.

### On the web

```bash
npm run web            # http://localhost:8090
```

The dev server runs on port 8090 because `healthsync mcp` uses 8081, Metro's usual port. The API answers cross-origin requests from `http://localhost` on any port in development, and sign-in returns to `http://localhost:8090/auth/callback`, which the server allows.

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

### On an Android emulator

The unit tests replace the phone's native parts, so the Android workflow (`.github/workflows/android.yml`) builds a release APK on every pull request that changes the app and runs three tests on an Android 15 emulator.

- `scripts/android-launch-test.sh` opens the app, leaves it, reopens it and opens the Health Connect privacy screen.
- `scripts/android-e2e/signed_in_test.py` signs in through the Chrome tab and uses the app against a real server with made-up data. It reads every screen, logs a dose with the date and time pickers, turns on reminders, connects Health Connect, shares the readout as a PDF, restarts and signs out. `server.py` runs the server, joined on one port like Caddy does. `health-writer/` is a tiny app that puts test records in Health Connect. `phone.py` reads the screen and taps.
- `scripts/android-e2e/passkeys_test.py` tries passkeys on the same emulator, after the signed-in test. See below.

The test build differs from the one that ships in one way. `HEALTHSYNC_ALLOW_HTTP_FOR_TESTS=1` lets it use plain http to reach the server on the same machine. A normal build never sets it and an EAS build refuses it.

When a step fails the other steps still run. The run's `android-test` artifact has a screenshot and the screen's XML for each step, logcat for each failure, and the server's log. The artifact is public, so use made-up data only. Screens are matched on visible text, so changing a title or a button's text may need a change in `signed_in_test.py`. Every `ErrorBanner` has the testID `error-banner`, and the test fails on any screen that shows one.

The emulator has no Google account and no screen lock, and Chrome on Android saves passkeys through Credential Manager and Google Password Manager, which need both. So the passkeys test tries the strongest proof it can and says which one it reached, in a line starting `BRANCH`.

- `full`. Chrome's DevTools socket is forwarded with adb, and the Custom Tab's page is given Chrome's virtual authenticator, which stands in for Credential Manager and the fingerprint. The test opens the Passkeys page from Profile, confirms with the password, adds a passkey, goes Back to the app, signs out and signs in again with that passkey on `/mcp-login`. The server must then hold one passkey, marked used. This proves the app's browser sheet, both pages and the server on Android Chrome.
- `fallback`, when DevTools or the virtual authenticator cannot be used there. With Chrome's data cleared first, so no website session is left over, Manage passkeys opens the Passkeys page in the Custom Tab in the session the app's short link starts (it says "Signed in as" the test account "for this page only"). Add a passkey shows (the page shows it only where WebAuthn is available) and reaches Chrome's passkey screen or the page's cancelled message ("Try again") without a crash. "Confirm it is you first." or "This page expired." there fails the test, because they mean the flow broke. Then Back to the app returns to Profile, and `/mcp-login` offers Sign in with a passkey. The line says why the full proof was not possible.

The test fails when even the fallback is not proven. Either way, a real passkey in Google Password Manager, made and used with a fingerprint, is proven only on the owner's phone, through Play internal testing. The `passkeys-test` folder of the artifact has a screenshot and the screen's XML at each step, `outcome.json` (every step and what it found), `cdp.jsonl` (every DevTools message and its answer, with private keys left out), logcat with a passkey excerpt, and the server's log.

With an emulator or a test phone attached, from this folder (it uninstalls healthsync from the phone first):

```bash
pip install -e "../..[dev]" -r scripts/android-e2e/requirements.txt
scripts/android-e2e/health-writer/build.sh health-writer.apk
python scripts/android-e2e/signed_in_test.py app-release.apk health-writer.apk
python scripts/android-e2e/passkeys_test.py app-release.apk
```

### iPhone simulator test

The iOS workflow (`.github/workflows/ios.yml`) builds a Release app for the iPhone simulator on a GitHub macOS runner, with no EAS build and no Apple account. It is signed ad hoc, which the simulator accepts. It runs on every pull request that changes the app, and by hand from the Actions tab.

- `scripts/ios-e2e/entitlements.py` fails the run when the built app lacks the HealthKit entitlement, which HealthKit needs even on a simulator.
- `scripts/ios-e2e/run.sh` boots the newest iPhone simulator, starts the same test server as the Android test (`scripts/android-e2e/server.py`, made-up data) and runs the Maestro flow `scripts/ios-e2e/signed-in.yaml`.
- The flow signs in through the system's sign-in sheet, checks Connections shows Apple Health and not Health Connect, connects Apple Health through Apple's sheet and waits for the first sync.
- `scripts/ios-e2e/check_server.py` then checks the server has the app's sign-in and a batch from Apple Health. The simulator's Health store is empty, so that first batch is empty, which still marks Apple Health synced.
- Then `run.sh` enrols Face ID and runs `scripts/ios-e2e/passkeys.yaml`, even when the first flow failed. See below.

Both flows put the keyboard away (`keyboard-away.yaml`) before tapping a field or button, because the keyboard's bar covers the middle of the screen and a tap there lands on the bar.

The simulator has no Apple account, and Face ID has no `simctl` command. `run.sh` enrols it with the BiometricKit notification the simulator's Features menu sends, and sends a matching face every 2 seconds while the passkeys flow runs (Maestro cannot call `xcrun`). The flow tries the strongest proof it can, and `check_server.py` says which one it reached, in a line starting `BRANCH`.

- `full`. Profile's Manage passkeys opens the Passkeys page in the app's private sign-in sheet, the flow confirms with the password, adds a passkey through Apple's passkey sheet and Face ID, goes Back to the app, signs out and signs in again with that passkey on `/mcp-login`. The server must then hold one passkey, marked used. This proves the app's sheet, both pages and the server on iPhone Safari's WebAuthn.
- `fallback`, when the simulator cannot make a passkey. Manage passkeys opens the Passkeys page for the right account, Add a passkey shows (the page shows it only where WebAuthn is available) and leads to Apple's passkey sheet or the page's error, Back to the app returns to Profile, and `/mcp-login` offers Sign in with a passkey. The line says what Add a passkey led to.

The run fails when even the fallback is not proven. The workflow sets `EXPECT_BRANCH: full`, so in CI it also fails when the flow reaches `fallback`, and says which branch it expected and which it reached. Either way, a real passkey in iCloud Keychain, made and used with Face ID, is proven only on the owner's phone, through TestFlight. The app opens the Passkeys page in a private (ephemeral) sheet, so it does not replace the person's Safari sign-in. The flow notes whether iOS treated the sheet as private (it then does not ask to use "localhost"). Run 51242176996 showed Apple's "Save a passkey?" sheet over the Passkeys page in the private sheet, so WebAuthn reaches the system there, and a `full` run shows a passkey is saved and used from it. `passkey-sheet.yaml` answers Apple's sheet with its main button, found by its id `ASAuthorizationControllerContinueButton`, then by its text, then by where it was in that run, and logs which way worked.

The run's `ios-test` artifact has the screenshots, Maestro's output, the server's log and the build log, plus the screen and the app's log when a step fails. For passkeys it also has `passkeys-outcome.json` (the branch, every `PASSKEY-STEP` line the flow logged and the passkeys on the server), `passkeys-simulator.txt` (the Face ID enrolment commands and their output) and `passkeys-system.log` (what the system logged about passkeys and Face ID). It is public, so use made-up data only. The flows match text, so changing a title or a button they use needs a change in `signed-in.yaml` or `passkeys.yaml`.

On a Mac with Xcode, from this folder, build as the workflow does (`EXPO_PUBLIC_API_URL=http://localhost:8099` and `HEALTHSYNC_ALLOW_HTTP_FOR_TESTS=1`), then

```bash
pip install -e "../..[dev]"
scripts/ios-e2e/run.sh ios/build/Build/Products/Release-iphonesimulator/healthsync.app
```

## API types

`src/api/schema.ts` is generated from `apps/api/openapi.json` with openapi-typescript. When the server's API changes, run `healthsync openapi` at the repository root, then:

```bash
npm run api:types
```

Commit both files. `npm run api:check` (and CI) fails when they disagree.

## Charts

The Charts screen (Glucose, Body and fitness, Labs) and the top of the Meals screen draw the chart specs from `GET /api/v1/charts/{tab}`, the same ones `src/healthsync/charts.py` builds for the website. `src/charts/` is a port of the website's `charts.js` to react-native-svg: line charts (zones, bands, shaded spans, reference lines, calculated points, end labels), horizontal bars, dumbbells, scatter plots with a trend line, tiles, section headings and tables. Each card has its source line and a "Show the numbers" table. Press and drag on a chart for a crosshair and tooltip; on the web, hovering works too. Colours come from `charts.css`, with separate light and dark steps. Zone fills are lighter in dark mode than in `charts.css`, because the app's cards are lighter than the website's page. SVG text does not follow the system text size by itself, so the layouts take a text size (13, times the system setting, up to 1.6) and make room for it.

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
- **Android.** `android.intentFilters` takes `ACTION_VIEW` (Open with) and `ACTION_SEND` (Share) for `text/csv`, `text/comma-separated-values` and `application/pdf`. Open with puts the file's `content://` address in the intent's data, which Expo Router passes to `src/app/+native-intent.tsx`. Share puts it in `EXTRA_STREAM`, which React Native's Linking never reads, so `plugins/with-incoming-intents.js` turns a shared file into the same view intent in `MainActivity`.
- **Web.** Choose file opens the browser's file picker, and a file can be dragged onto the upload area.

These need a development build (`npx expo run:ios` or `run:android`, or an EAS build), because Expo Go cannot declare document types or intent filters. After changing them, run `npx expo prebuild --clean` or rebuild.

## Dose reminders

`src/notifications/` schedules local notifications with expo-notifications (the `expo-notifications` plugin is in `app.config.ts`). No push token is requested and no push service is used. `reminders.ts` turns the reminder plan in `GET /api/v1/doses/status` into dated notifications with identifiers starting `dose-`, cancels only those, and schedules them again. `useDoseReminders` in the tabs layout does this when the app starts and each time it comes to the front, and opens Doses when a reminder is tapped; the Doses screen does it after logging a dose or changing a schedule. On Android the notifications go to the channel "Dose reminders". Permission is asked only after the Doses screen explains why, and More shows its state with a link to the system settings. `notifier.web.ts` stands in on the web, where reminders are not available.

The countdown text ("Last dose 3 days 4 hours ago", "Next dose in 2 days 20 hours, Sunday 8:00 am") is worked out in `src/lib/countdown.ts` from the seconds the server sent plus the time gone by, so it never depends on the phone's time zone.

## Health Connect (Android)

The app reads Health Connect on Android and sends new records to `POST /api/v1/ingest` (see "Sending phone health data" in [`docs/api.md`](../../docs/api.md)). It only reads; it never writes to Health Connect. On iPhone and the web the feature is hidden, and the Connections screen shows the Health Connect light only once an Android phone has sent data, with a note that connecting happens on the phone.

### How it fits together

| File                                          | What it does                                                                                                                                                                                                                                                                                                                                                                                                                          |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/health/catalog.ts`                       | The data types read, their Android permissions and the reason for each. The explanation screen, the Connections card and `store/google-play.md` follow it. `app.config.ts` writes the same permissions out (Expo reads it without the app's TypeScript) and a test checks they match                                                                                                                                                  |
| `src/health/mapping.ts`                       | One Health Connect record to ingest samples. Times keep the record's zone offset. Heart rate becomes one mean per 5 minute slot, with ids like `{record id}:{slot}`                                                                                                                                                                                                                                                                   |
| `src/health/batch.ts`                         | Batches of at most 1,000 samples and 4 MB, inside the server's 2,000 and 5 MB                                                                                                                                                                                                                                                                                                                                                         |
| `src/health/engine.ts`                        | One run. Per type, the first run reads the last 30 days (90 when past data is allowed), later runs ask Health Connect for changes since a stored token, and an expired token reads again from a day before the last sync. A type's cursor moves after every accepted batch, so a run cut off anywhere carries on from there (see "A sync that is cut off"). A run with nothing new sends one empty batch, which keeps the light green |
| `src/health/storage.ts`                       | The on/off switch, a cursor per type (with how far an unfinished read has come) and the last run's report, in secure storage                                                                                                                                                                                                                                                                                                          |
| `src/health/service.ts`                       | Connect, disconnect, Sync now, the checks before a run (connected, signed in, Health Connect available, permissions) and one run at a time                                                                                                                                                                                                                                                                                            |
| `src/health/native.android.ts`                | react-native-health-connect. `native.ts` stands in on iPhone and the web                                                                                                                                                                                                                                                                                                                                                              |
| `src/health/background.android.ts`, `task.ts` | The background task, about every 3 hours (every 15 minutes while a first sync is half finished), with expo-background-task                                                                                                                                                                                                                                                                                                            |
| `src/screens/HealthConnectCard.tsx`           | The card on Connections                                                                                                                                                                                                                                                                                                                                                                                                               |
| `src/screens/HealthConnectPrivacyScreen.tsx`  | `/health-connect/privacy`, why each type is read, with the Privacy Policy                                                                                                                                                                                                                                                                                                                                                             |

Syncs run when the app opens or returns to the foreground (at most every 15 minutes), from Sync now, and in the background about every 3 hours. Android's WorkManager runs the background task only with a network connection and holds it back in Doze and battery saver; a run that fails or is skipped waits for the next one. Background runs need Health Connect's background access permission; without it, syncing happens only while the app is open.

### A sync that is cut off

A first sync can be over 100,000 samples, so it has to survive the person leaving the app.

- The changes token is taken before the first read of a type and kept until that read is done, so records written meanwhile arrive as changes.
- Records are read newest first, a page at a time, and after each accepted batch the type's cursor saves one time, `pending.before`. Everything that starts at that time or later is on the server. The next run reads what is older, then the changes since the token.
- The batch under way when the run was cut may be sent twice. The server ignores ids it has.
- A cursor without `pending` is done. That is also the format of 0.2.3 and earlier, so an update does not start anyone over. A cursor with a damaged `pending` is dropped and the type starts over, because it would otherwise claim to be done.

What happens when the app goes to the background, with the libraries already here:

- Android lets the app run for a short while, then freezes it. React Native also stops its timers, so a pause before a retry waits. When the app comes back the run goes on, and a pause is cut short. If Android closed the app, opening it starts a new run at once, without the 15 minute limit, while any type is unfinished.
- With background access allowed, the background task is registered for every 15 minutes (the least expo-background-task allows) while something is unfinished, and goes back to 3 hours with the next sync from the open app that leaves nothing unfinished. A background run ends itself after 8 minutes, because Android stops it at 10, and does not retry in place. Android still decides when it runs.
- Setting a new interval cancels a background run under way, so only the open app does it. Until then the extra runs check the last sync and do nothing.

Options not taken, because they need new native code:

- A foreground service (type `dataSync` or `health`) with a notification would keep the first sync going after the person leaves. It needs a declaration in Google Play, and Android 15 limits `dataSync` to 6 hours a day.
- A WorkManager job of our own, started as soon as the app closes, would avoid the 15 minute wait.

Keeping the screen awake during a first sync is another option. expo-keep-awake already comes with Expo, but it helps only while the app stays open.

Health Connect's permission dialog links to the app's privacy screen through `androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE` (Android 13 and earlier) and the `ViewPermissionUsageActivity` alias for `VIEW_PERMISSION_USAGE` (Android 14 and later). The react-native-health-connect config plugin adds both to the manifest, and `plugins/with-incoming-intents.js` turns either intent into `healthsync://health-connect/privacy`.

Not handled yet. Edits and deletions in Health Connect are not sent (the server keeps the first copy of a record and has no delete), deleted records are only counted in the run's report. react-native-health-connect 5.0 never reports the past data (history) permission as granted, so the app asks Health Connect for 90 days and Health Connect returns 30 when it was not allowed. A workout's distance and energy come from the records present when it is first sent.

### Trying it on a phone

Health Connect needs a development or preview build (not Expo Go) on Android 9 or later, with Health Connect installed (built in from Android 14; from Google Play before that). There is no Health Connect on emulators without Google Play.

```bash
npx eas-cli@latest build --profile development --platform android
# or, with Android Studio installed
npx expo run:android
```

1. Put some data in Health Connect. Connect an app that writes to it (Fitbit, Samsung Health, Google Fit, a scale or CGM app), or use the Health Connect Toolbox app to add test records.
2. Sign in, open More, then Connections, and tap Connect Health Connect, then Continue. Health Connect lists every type; allow what you want, and turn on "Access past data" and "Access data in the background" if offered.
3. The first sync starts at once. The card shows which types are allowed, the last sync and its counts, and the light turns green once the server has the batch.
4. To check the background task, leave the phone with a network connection for about 3 hours (Android picks the moment) and look at the last sync time on the card. In a debug build, `BackgroundTask.triggerTaskWorkerForTestingAsync()` from expo-background-task runs it at once.
5. Disconnect stops syncing and forgets the cursors. To take back the permissions too, remove healthsync in Health Connect's settings (the card has a button).

Until Google approves the Health Connect declaration (see `store/google-play.md`), a build from Google Play cannot read Health Connect; development and internal builds can.

## Left for later tasks

- Apple Health, push notifications from the server and store release are separate tasks.
