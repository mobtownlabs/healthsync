# Apple Health on iPhone

## Intent

The first iPhone release of healthsync must read Apple Health, the way the Android app reads Health Connect. The owner develops once and ships to both stores, so Apple Health is a second reader behind the interface the Health Connect code already uses, not a second app. Nothing goes to TestFlight before this is in.

## Goals

- On iPhone, healthsync reads Apple Health (HealthKit) and sends new samples to `POST /api/v1/ingest` with `platform: "apple_health"`. The server already accepts this platform, stores it in `phone_samples` and applies the duplicate rules (Oura and Garmin first, Clarity first for glucose, phone readings fill gaps).
- The same types as Health Connect: steps, active energy, heart rate, resting heart rate, HRV, sleep with stages, workouts (with distance and energy), weight, body fat, lean body mass, blood pressure, blood glucose, blood oxygen, respiratory rate, VO2 max, dietary energy and macros (as Health Connect's Nutrition).
- The same three places as Android: an Apple Health card under Connections, the phone step of the first sign-in setup, and syncing on open, on Sync now and in the background.
- Tests: unit tests with Apple-shaped samples, and a CI job on a GitHub macOS runner that builds for the iPhone simulator, launches, signs in to the e2e test server and finds the Apple Health card.

## Non-goals

- Writing to Apple Health. Read only, as on Android.
- Apple Watch, clinical records, ECG, mindfulness, menstrual or other types Health Connect does not read.
- TestFlight external testing or the public App Store listing.

## Anti-goals

- Two copies of the sync engine. A fix to batching, retries or cursors must reach both platforms.
- Saying the person allowed something we cannot know. Apple hides read permission status, so the app never claims "allowed N of M" on iPhone.
- Sending Apple's HRV as RMSSD. Apple reports SDNN; it goes to the server as `hrv_sdnn` and never fills the HRV charts.

## Constraints

- Expo SDK 58, one codebase. Platform code lives in `.ios.ts` / `.android.ts` files behind `native.types.ts`.
- HealthKit entitlement and `NSHealthShareUsageDescription` in the app config. `NSHealthUpdateUsageDescription` is not set (no writing). The App ID capability is turned on by EAS from the entitlement when it builds with the App Store Connect key.
- No real hostnames, account IDs or health values in the repo; fixtures are made up.
- UI text follows the house style (no colons or double hyphens as dashes).

## Approaches considered

1. **An iOS adapter behind the existing reader interface (chosen).** `native.ios.ts` reads HealthKit and turns each sample into the record shapes `mapping.ts` already maps (Steps, HeartRate, SleepSession with stages and so on). HealthKit anchored queries play the part of Health Connect change tokens: the anchor is stored as the token. The engine, batching, retries, storage and the service stay shared; the service sends the platform the native module names. Cost: an adapter layer and an HRV case. Gain: one engine.
2. **A separate Apple sync engine.** Simpler adapter, but two engines to keep in step. Rejected (anti-goal).
3. **A native Swift module of our own.** Full control, but a native build to maintain and no gain over a maintained library. Rejected.

Library: `@kingstinct/react-native-healthkit` (maintained, updated October 2026, Expo config plugin, anchored queries and background delivery). `react-native-health` has not changed since 2024 and is not used.

## Design

- **Reader.** `native.ios.ts` implements the native interface: `supported` true, `availability()` from HealthKit's availability, `requestPermissions()` shows Apple's sheet for every read type, `grants()` reports that the sheet has been shown (Apple does not say what was allowed), `openSettings()` opens the Health app's data access page where possible, else the app's Settings. `readRecords` reads a time window per type, `getChanges` runs an anchored query from the stored anchor.
- **Mapping.** HealthKit quantity samples become the matching record shapes with their units converted as `mapping.ts` expects. Sleep analysis samples (in bed, core, deep, REM, awake) that touch each other and come from one source become one SleepSession with stages. Workouts carry their own distance and energy. Apple's HRV is SDNN and is sent as `hrv_sdnn`. Blood pressure correlations become one reading. Dietary samples recorded together become one Nutrition record.
- **Platform.** The native module names its platform, and the service sends `apple_health` or `health_connect` accordingly. The server's upload log, lights and duplicate rules already handle both.
- **History.** The first sync reads 90 days back on iPhone (Apple has no 30 day limit).
- **Background.** HealthKit background delivery wakes the app when a read type gets new data (Apple decides how often, usually at most hourly); the woken app runs the same sync. `expo-background-task` on iOS is the fallback, as on Android. Opening the app and Sync now sync as today.
- **Screens.** The Health Connect card becomes a phone health card that names Apple Health or Health Connect. On iPhone it shows when it last read and what it sent, and says where to change access (Settings, then Health, then Data Access and Devices, then healthsync), instead of an allowed count. The privacy explanation screen and the setup step say Apple Health on iPhone.
- **Setup checklist.** The phone step counts as done once a batch has arrived from either platform (already true on the server).

## Testing

- Unit tests for every mapped type, with Apple-shaped fixtures, including sleep grouping, SDNN, blood pressure correlations, workouts with distance and energy, and anchors standing in for change tokens.
- Service tests that an iPhone sync sends `platform: "apple_health"` and backfills 90 days.
- A CI job on `macos` that builds a simulator release build, boots a simulator, signs in to the e2e server with made-up data, opens Connections and finds the Apple Health card, and saves screenshots. It runs when a pull request changes the app.
- The owner's real check on TestFlight, after merge.

## Left to the builder

The exact HealthKit identifiers for each type, the adapter's file layout, how the CI job drives the simulator (XCUITest, Maestro or `simctl` with screenshots), and whether the privacy screen is shared or split per platform.
