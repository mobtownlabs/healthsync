# Apple Health on iPhone Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On iPhone the app reads Apple Health (HealthKit) through the same sync engine as Health Connect and sends samples to `POST /api/v1/ingest` with `platform: "apple_health"`, with a CI job that proves a simulator build launches, signs in and connects.

**Architecture:** A HealthKit adapter behind the existing `HealthConnectNative` interface. Pure code in `src/health/hk/` turns Apple-shaped samples into the record shapes `mapping.ts` already maps, and a reader there turns HealthKit anchored queries into the engine's `readRecords` and `getChanges` (the anchors, stored as JSON, are the change tokens). `native.ios.ts` and `background.ios.ts` are the only files that load `@kingstinct/react-native-healthkit` at runtime. The engine, batching, storage and service stay shared; the native module names its platform and the service sends it.

**Tech Stack:** Expo SDK 58, React Native 0.88, TypeScript, jest (jest-expo, default platform ios), `@kingstinct/react-native-healthkit` 16.2.0 with `react-native-nitro-modules`, `expo-background-task`, GitHub Actions macOS runner, Xcode simulator, Maestro.

**Spec:** `docs/superpowers/specs/2026-12-22-apple-health-design.md`

## Global Constraints

- Expo SDK 58, one codebase. Platform code lives in `.ios.ts` / `.android.ts` files behind `native.types.ts`. Files under `src/health/hk/` import the library with `import type` only, so `npx expo export --platform web` never bundles it.
- Library: `@kingstinct/react-native-healthkit` `16.2.0` exactly, with peer `react-native-nitro-modules` (`>=0.35`, latest is 0.37.2). Install both with `npx expo install`. `react-native-health` is not used.
- Read only. `NSHealthUpdateUsageDescription` is not set (plugin option `false`), no `toShare` in any authorization request.
- The server already accepts `platform: "apple_health"`. Sample type names and units are those in `src/healthsync/ingest.py` `SCALARS`, `NUTRITION`, `WORKOUT`, `SLEEP_STAGES`. No server change in this plan.
- Apple's HRV is SDNN and goes as `hrv_sdnn`, never `hrv_rmssd`.
- Never claim "allowed N of M" on iPhone. Apple hides read permission status.
- First sync on iPhone reads 90 days back (`BACKFILL_DAYS_WITH_HISTORY`).
- No real hostnames, account IDs, names or health values. Fixtures are made up (UUIDs like `00000000-0000-4000-8000-0000000000NN`, bundle ids under `com.example.`).
- UI text: no colons or double hyphens used as dashes.
- App checks, all in `apps/app`, must pass at the end of every task: `npm run typecheck`, `npm run lint`, `npm run format:check`, `npx jest`, `npm run api:check`, `npx expo export --platform web`.
- jest resolves `.ios.ts` first (the `@react-native/jest-preset` haste default platform is `ios`), so every test that imports `service.ts` loads `native.ios.ts` and `background.ios.ts`. The global mocks from Task 1 keep that safe.
- Commits end with the two trailer lines `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_014nacBmyvH6LS9wZt8Dgvbh`. Stage named files only.

## Review Focus

- **An anchor taken from an empty query.** `getChanges(type)` with no token takes an anchor from a query filtered to "from now". If HealthKit returns its initial anchor for an empty result, the next change query would return all history. The token carries a `floor` date, and every change query is filtered to `startDate >= floor`, so the worst case is one repeat of the 90-day backfill. Task 4 test `changes are filtered to the token's floor`.
- **A background wake while the phone is locked.** HealthKit data is unreadable then. Expected: the run is skipped quietly and nothing is marked as an error. Task 5 test `initialize is false while protected data is unavailable` and Task 2 test `skips with the platform's name when it does not start`.
- **Percentages as fractions.** HealthKit's `%` unit gives 0 to 1. Body fat 0.21 must arrive as 21 `%`, SpO2 0.97 as 97 `%`, or the server rejects them (range 2 to 75, 50 to 100). Task 3 test `percent types arrive as 0 to 100`.
- **A person who turns everything off in Apple's sheet.** The app cannot know, so it stays "connected" and receives nothing. Expected: the card never says what was allowed and tells where to change access. Task 6 test `the iPhone card names no allowed types and says where to change access`.
- **Two sources for one night.** The iPhone writes "in bed" and the Watch writes stages for the same night. Expected: one session per source, and an in-bed-only group is not sent as sleep. Task 3 tests `groups stages per source` and `skips a night that is only in bed`.

---

### Task 1: Library, app config and test mocks

**Files:**
- Modify: `apps/app/package.json`, `apps/app/package-lock.json` (via `npx expo install @kingstinct/react-native-healthkit@16.2.0 react-native-nitro-modules`)
- Modify: `apps/app/app.config.ts`
- Modify: `apps/app/jest.setup.ts`
- Test: `apps/app/src/__tests__/healthService.test.ts` (the `describe('app.config.ts')` block)

**Interfaces:**
- Produces: global jest mocks for `@kingstinct/react-native-healthkit`, `expo-background-task` and `expo-task-manager`, every export a `jest.fn()`; the HealthKit mock also exports `UpdateFrequency = { immediate: 1, hourly: 2, daily: 3, weekly: 4 }` and `AuthorizationRequestStatus = { unknown: 0, shouldRequest: 1, unnecessary: 2 }`. Later tests override with `jest.mocked(...)`.

- [ ] **Step 1: Write the failing tests** in the `app.config.ts` describe block.

```ts
it('reads Apple Health, never writes, with background delivery', () => {
  const { plugins = [], ios } = appConfig({ config: {} } as never);
  const hk = plugins.find((p) => Array.isArray(p) && p[0] === '@kingstinct/react-native-healthkit');
  expect(hk).toBeDefined();
  const opts = (hk as [string, Record<string, unknown>])[1];
  expect(opts.NSHealthUpdateUsageDescription).toBe(false);
  expect(opts.background).toBe(true);
  expect(String(opts.NSHealthShareUsageDescription)).toMatch(/^healthsync reads/);
  expect(String(opts.NSHealthShareUsageDescription)).not.toMatch(/:| -- /);
  expect(JSON.stringify(ios?.infoPlist ?? {})).not.toContain('NSHealthUpdateUsageDescription');
  expect(plugins).toContain('expo-background-task');
});

it('allows plain http to this machine on iPhone only for the test build', () => {
  const plain = appConfig({ config: {} } as never);
  expect(plain.ios?.infoPlist?.NSAppTransportSecurity).toBeUndefined();
  process.env.HEALTHSYNC_ALLOW_HTTP_FOR_TESTS = '1';
  try {
    const test = appConfig({ config: {} } as never);
    expect(test.ios?.infoPlist?.NSAppTransportSecurity).toEqual({
      NSAllowsArbitraryLoads: false,
      NSAllowsLocalNetworking: true,
    });
  } finally {
    delete process.env.HEALTHSYNC_ALLOW_HTTP_FOR_TESTS;
  }
});
```

- [ ] **Step 2: Run** `npx jest src/__tests__/healthService.test.ts -t "app.config"`. Expected: the two new tests FAIL.

- [ ] **Step 3: Install and configure.**
  - `npx expo install @kingstinct/react-native-healthkit@16.2.0 react-native-nitro-modules`, then pin the healthkit entry to `"16.2.0"` (no caret).
  - In `app.config.ts` plugins, after `'react-native-health-connect'`, add `['@kingstinct/react-native-healthkit', { NSHealthShareUsageDescription: 'healthsync reads the health data you allow, such as steps, sleep, heart rate, workouts, weight, blood pressure and glucose, and sends it to your own healthsync server for your charts and your Claude connector.', NSHealthUpdateUsageDescription: false, background: true }]` with a comment that the plugin adds the HealthKit and background-delivery entitlements, and `'expo-background-task'` (adds `UIBackgroundModes` `processing` and the BGTask identifier on iOS).
  - `ios.infoPlist` gets `...(allowHttp() ? { NSAppTransportSecurity: { NSAllowsArbitraryLoads: false, NSAllowsLocalNetworking: true } } : {})`. Update the `allowHttp` comment to name the iOS test too.
  - `jest.setup.ts`: add the three global mocks named in Interfaces. Each mocked function resolves to a harmless default (`false`, `null`, `[]`, `{ samples: [], deletedSamples: [], newAnchor: 'a0' }` for the anchored queries).

- [ ] **Step 4: Verify.**
  - `npx jest` passes (all suites).
  - `npx expo config --type introspect --json | node -e "const c=JSON.parse(require('fs').readFileSync(0,'utf8'));const e=c.ios.entitlements;if(!e['com.apple.developer.healthkit']||!e['com.apple.developer.healthkit.background-delivery'])process.exit(1);if(c.ios.infoPlist.NSHealthUpdateUsageDescription)process.exit(2)"` exits 0.
  - `npx expo export --platform web` succeeds.

- [ ] **Step 5: Commit** `package.json package-lock.json app.config.ts jest.setup.ts src/__tests__/healthService.test.ts` as "Add the HealthKit library and its config".

---

### Task 2: The native module names its platform, shared code follows

**Files:**
- Modify: `apps/app/src/health/native.types.ts`, `native.ts`, `native.android.ts`
- Modify: `apps/app/src/health/records.ts`, `mapping.ts`, `engine.ts`, `time.ts`, `service.ts`
- Test: `apps/app/src/__tests__/healthMapping.test.ts`, `healthSync.test.ts`, `healthService.test.ts`

**Interfaces:**
- Produces (`native.types.ts`): `export type PhonePlatform = 'apple_health' | 'health_connect';` and two new members of `HealthConnectNative`: `platform: PhonePlatform` and `name: 'Apple Health' | 'Health Connect'`. `native.ts` (web stub) and `native.android.ts` use `'health_connect'` and `'Health Connect'`.
- Produces (`records.ts`): `HrvRecord = Instant & { heartRateVariabilityMillis: number; measure?: 'rmssd' | 'sdnn' }`; `ExerciseRecord = Interval & { exerciseType: number; title?: string; activity?: string; totals?: WorkoutTotals }`. `activity`, when set, is used as the workout name instead of `exerciseName(exerciseType)`.
- Produces (`time.ts`): `zoneOffsetAt(timeZone: string | undefined, ms: number): ZoneOffset` returning `{ totalSeconds }` from `Intl.DateTimeFormat` with that zone, or `undefined` for a missing or unknown zone (callers then fall back to the device offset through `withOffset`).
- Produces (`engine.ts`): `SyncOptions.sourceName?: string` (default `'Health Connect'`), used in the "Some data could not be read from ..." message. In `toSamples`, an `ExerciseSession` record with its own `totals` uses them and does not call `reader.workoutTotals`.
- Produces (`service.ts`): the ingest body sends `platform: d.native.platform`; `runSync` gets `sourceName: d.native.name`; every skip message that says "Health Connect" uses `d.native.name` instead. New `export function phoneHealth(): { supported: boolean; platform: PhonePlatform; name: string }`, read from the current deps' `native`, so screens and their tests (which swap deps with `setHealthConnectDeps`) agree on the platform. Screens never import `@/health/native` directly, because under jest that always resolves to `native.ios.ts`.

- [ ] **Step 1: Write the failing tests.**
  - `healthMapping.test.ts` `it('sends SDNN as hrv_sdnn and RMSSD as hrv_rmssd')`: `mapRecord('HeartRateVariabilityRmssd', { time, metadata: { id: 'x' }, heartRateVariabilityMillis: 48.2, measure: 'sdnn' })[0]` has `type: 'hrv_sdnn'`, `value: 48.2`, `unit: 'ms'`; without `measure` the type is `'hrv_rmssd'`.
  - `it('uses a workout's own totals and activity')`: `mapRecord('ExerciseSession', { ...interval, exerciseType: 0, activity: 'running', totals: { energyKcal: 410, distanceMeters: 6200 } })[0]` has `activity: 'running'`, `values: { energy: 410, distance: 6.2 }`.
  - `describe('zoneOffsetAt')`: `zoneOffsetAt('America/New_York', Date.UTC(2026, 11, 5, 12))` is `{ totalSeconds: -18000 }`; in July `-14400`; `zoneOffsetAt('Not/AZone', 0)` and `zoneOffsetAt(undefined, 0)` are `undefined`.
  - `healthSync.test.ts` `it('does not ask the reader for totals a workout already has')`: reader `workoutTotals` is a `jest.fn()` never called when the record carries `totals`; the error message test checks `sourceName: 'Apple Health'` gives `'Some data could not be read from Apple Health (1 type). It will be tried again next time.'`
  - `healthService.test.ts`: the `setup()` fake gets `platform` and `name` options (default Health Connect); `it('phoneHealth follows the native module')` checks it returns the fake's `platform` and `name`. New `it('an iPhone sync sends apple_health and reads 90 days back')`: native with `platform: 'apple_health'`, `name: 'Apple Health'`, grants `{ types: ['Steps'], background: true, history: null }`; after `syncHealthConnect('manual')` the POST body has `platform: 'apple_health'` and `reader.readRecords` was first called with `startMs === NOW - 90 * DAY`. New `it('skips with the platform\'s name when it does not start')`: `initialize` resolves `false`, the outcome's `skipped` is `'Apple Health did not start.'`.

- [ ] **Step 2: Run** `npx jest src/__tests__/healthMapping.test.ts src/__tests__/healthSync.test.ts src/__tests__/healthService.test.ts`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement** the Interfaces above. Every existing test fake of `HealthConnectNative` (`healthService.test.ts`, `HealthConnectCard.test.tsx`, `ConnectionsScreen.test.tsx`, `SetupScreen.test.tsx`) gains `platform: 'health_connect'` and `name: 'Health Connect'`. `zoneOffsetAt` reads the zone's wall clock with `formatToParts` (`hourCycle: 'h23'`) and subtracts the instant. Keep the existing Health Connect copy word for word on Android.

- [ ] **Step 4: Run** the same command, then `npx jest`. Expected: PASS.

- [ ] **Step 5: Commit** the listed files as "Name the phone platform in the shared sync code".

---

### Task 3: HealthKit catalog and sample conversion (pure)

**Files:**
- Create: `apps/app/src/health/hk/catalog.ts`
- Create: `apps/app/src/health/hk/convert.ts`
- Test: `apps/app/src/__tests__/healthKitConvert.test.ts`

**Interfaces:**
- Consumes: record types from `records.ts` (Task 2 shapes), `HcRecordType` from `catalog.ts`, `zoneOffsetAt` from `time.ts`.
- Produces (`hk/catalog.ts`, no runtime import of the library):

```ts
export type HkKind = 'quantity' | 'category' | 'correlation' | 'workout';
export type HkReadType = {
  recordType: HcRecordType;        // the engine's type this feeds
  kind: HkKind;
  query: string[];                 // identifiers queried
  permissions: string[];           // identifiers in requestAuthorization toRead
  unit?: string;                   // unit passed to quantity queries
  label: string;
  reason: string;
  sent: boolean;
};
export const HK_READ_TYPES: readonly HkReadType[];
export const HK_PERMISSIONS: readonly string[];       // every permission, de-duplicated
export const HK_BACKGROUND_TYPES: readonly string[];  // permissions of sent types
```

  The table, in this order:

  | recordType | kind | query | permissions | unit |
  |---|---|---|---|---|
  | Steps | quantity | `HKQuantityTypeIdentifierStepCount` | same | `count` |
  | Distance (sent false) | quantity | none | `HKQuantityTypeIdentifierDistanceWalkingRunning`, `...DistanceCycling`, `...DistanceSwimming` | |
  | ActiveCaloriesBurned | quantity | `HKQuantityTypeIdentifierActiveEnergyBurned` | same | `kcal` |
  | HeartRate | quantity | `HKQuantityTypeIdentifierHeartRate` | same | `count/min` |
  | RestingHeartRate | quantity | `HKQuantityTypeIdentifierRestingHeartRate` | same | `count/min` |
  | HeartRateVariabilityRmssd | quantity | `HKQuantityTypeIdentifierHeartRateVariabilitySDNN` | same | `ms` |
  | SleepSession | category | `HKCategoryTypeIdentifierSleepAnalysis` | same | |
  | ExerciseSession | workout | `HKWorkoutTypeIdentifier` | same | |
  | Weight | quantity | `HKQuantityTypeIdentifierBodyMass` | same | `kg` |
  | BodyFat | quantity | `HKQuantityTypeIdentifierBodyFatPercentage` | same | `%` |
  | LeanBodyMass | quantity | `HKQuantityTypeIdentifierLeanBodyMass` | same | `kg` |
  | BloodPressure | correlation | `HKCorrelationTypeIdentifierBloodPressure` | `HKQuantityTypeIdentifierBloodPressureSystolic`, `...Diastolic` | |
  | BloodGlucose | quantity | `HKQuantityTypeIdentifierBloodGlucose` | same | `mg/dL` |
  | OxygenSaturation | quantity | `HKQuantityTypeIdentifierOxygenSaturation` | same | `%` |
  | RespiratoryRate | quantity | `HKQuantityTypeIdentifierRespiratoryRate` | same | `count/min` |
  | Vo2Max | quantity | `HKQuantityTypeIdentifierVO2Max` | same | `ml/(kg*min)` |
  | Nutrition | quantity | `...DietaryEnergyConsumed`, `...DietaryCarbohydrates`, `...DietaryProtein`, `...DietaryFatTotal` | same | (per identifier `kcal`, `g`, `g`, `g`) |

  Labels and reasons copy `HC_DATA_TYPES`, except HRV's reason is `'Heart rate variability (SDNN, as Apple measures it) trends, a recovery measure.'` and Distance's is `'The distance of each workout.'`. A correlation type is never in `permissions` (HealthKit refuses to authorize one).
- Produces (`hk/convert.ts`): plain input shapes (what `toJSON()` and the sample queries return) and one converter per kind, each returning records for `mapRecord`:

```ts
export type HkSample = { uuid: string; startDate: Date | string; endDate: Date | string;
  sourceRevision?: { source?: { bundleIdentifier?: string; name?: string } };
  device?: { manufacturer?: string; model?: string; name?: string } | null;
  metadata?: Record<string, unknown> };
export type HkQuantity = HkSample & { quantityType: string; quantity: number; unit: string };
export type HkCategory = HkSample & { categoryType: string; value: number };
export type HkCorrelation = HkSample & { objects: readonly (HkQuantity | HkCategory)[] };
export type HkWorkout = HkSample & { workoutActivityType: number;
  totalEnergyBurned?: { unit: string; quantity: number };
  totalDistance?: { unit: string; quantity: number } };

export const SLEEP_GAP_MS = 30 * 60 * 1000;
export function quantityRecords(type: HcRecordType, samples: readonly HkQuantity[]): AnyRecord[];
export function heartRateRecords(samples: readonly HkQuantity[], slotMs?: number): AnyRecord[];
export function sleepRecords(samples: readonly HkCategory[]): AnyRecord[];
export function bloodPressureRecords(c: readonly HkCorrelation[]): AnyRecord[];
export function workoutRecords(w: readonly HkWorkout[]): AnyRecord[];
export function nutritionRecords(samples: readonly HkQuantity[]): AnyRecord[];
export function workoutActivity(type: number): string;
```

  Rules each converter follows:
  - Metadata: `{ id: uuid, dataOrigin: bundleIdentifier, device: { manufacturer, model } }`. Offsets: `zoneOffsetAt(metadata.HKTimeZone, startMs)` as `zoneOffset` or `startZoneOffset`/`endZoneOffset`.
  - Quantity records use the Health Connect field each mapper reads (`count`, `energy.inKilocalories`, `beatsPerMinute`, `heartRateVariabilityMillis` with `measure: 'sdnn'`, `weight.inKilograms`, `percentage`, `mass.inKilograms`, `level.inMilligramsPerDeciliter` (or `inMillimolesPerLiter` when the unit is `mmol/L`), `rate`, `vo2MillilitersPerMinuteKilogram`). A `%` quantity is multiplied by 100. A sample whose unit is not the one asked for in `HK_READ_TYPES` is dropped.
  - Heart rate: one `HeartRateRecord` per source bundle id and clock slot (`HEART_RATE_SLOT_MS`), id `hr:<bundleId>:<slot seconds>`, its `samples` the slot's readings.
  - Sleep: group by bundle id, sort by start, join while the gap to the group's end is at most `SLEEP_GAP_MS`. Stage numbers are Health Connect's: asleep unspecified (1) to 2, awake (2) to 1, core (3) to 4, deep (4) to 5, REM (5) to 6. In bed (0) samples are dropped from a group that has any other stage, and a group of only in bed is not returned. Id `<first uuid>:<last uuid>` (the server keeps the longest of overlapping sessions, so a night sent again as it grows is safe).
  - Blood pressure: systolic and diastolic from `objects` by `quantityType`, only when the unit is `mmHg` (case-insensitive), id the correlation's uuid.
  - Workouts: `activity: workoutActivity(workoutActivityType)`, `totals` from `totalEnergyBurned` (kcal; `kJ` times 0.239006) and `totalDistance` (m; `km` times 1000, `mi` times 1609.344, `yd` times 0.9144).
  - `workoutActivity`: 37 running, 52 walking, 13 biking, 46 swimming, 24 hiking, 57 yoga, 50 and 20 strength_training, 63 high_intensity_interval_training, 35 rowing, 16 elliptical, 44 and 68 stair_climbing, 14 and 77 and 78 dancing, 66 pilates, 48 tennis, 41 soccer, 6 basketball, 21 golf, 8 boxing, 28 martial_arts, 61 skiing, 67 snowboarding, 64 jump_rope, 79 pickleball, anything else other_workout.
  - Nutrition: group by bundle id plus identical start and end ms into one `NutritionRecord` (`energy.inKilocalories`, `totalCarbohydrate.inGrams`, `protein.inGrams`, `totalFat.inGrams`), id the uuid of the first member in the order energy, carbohydrate, protein, fat.

- [ ] **Step 1: Write the failing tests** in `healthKitConvert.test.ts`. Each runs the converter, then `mapRecord`, and asserts on the ingest samples.
  - `it('maps steps with the offset of the zone it was recorded in')`: a `StepCount` sample 812 `count`, 14:00 to 14:10 UTC, `metadata.HKTimeZone: 'America/New_York'` gives `{ type: 'steps', value: 812, unit: 'count', start: '2026-12-05T09:00:00-05:00', end: '2026-12-05T09:10:00-05:00', source_app: 'com.example.app', device: 'Example Inc. Watch' }`.
  - `it('percent types arrive as 0 to 100')`: body fat 0.21 gives `{ type: 'body_fat', value: 21, unit: '%' }`; SpO2 0.97 gives `{ type: 'spo2', value: 97 }`.
  - `it('sends Apple HRV as hrv_sdnn')`: 48.2 `ms` gives `type: 'hrv_sdnn'`, never `hrv_rmssd`.
  - `it('maps every quantity type to its ingest type and unit')`: one table-driven case per row (resting heart rate `bpm`, weight `kg`, lean mass `kg`, glucose `mg/dL`, respiratory rate `/min`, VO2 max `mL/kg/min`, active energy `kcal` with an end time).
  - `it('drops a sample in a unit it did not ask for')`: glucose with unit `mmol/L` maps to `mmol/L`; weight with unit `lb` gives nothing.
  - `it('keeps one heart rate per source and 5 minute slot')`: three readings in one slot from one source and one from another source give two samples, means correct, ids distinct and stable across two calls.
  - `it('groups stages per source')`: Watch core, deep, REM, awake back to back plus an iPhone in-bed sample over the same night give two groups; the Watch session has stages `light`, `deep`, `rem`, `awake` and no `in_bed`.
  - `it('splits a night at a gap over 30 minutes')`: two runs of stages 45 minutes apart give two sessions.
  - `it('skips a night that is only in bed')`: only in-bed samples give `[]`.
  - `it('makes one blood pressure reading from a correlation')`: systolic 118 and diastolic 76 `mmHg` give `{ type: 'blood_pressure', values: { systolic: 118, diastolic: 76 }, unit: 'mmHg', external_id: <correlation uuid> }`.
  - `it('carries a workout\'s own distance and energy')`: running, 410 kcal, 6200 m gives `activity: 'running'`, `values: { energy: 410, distance: 6.2 }`; a `kJ` energy and a `mi` distance are converted; type 3000 gives `other_workout`.
  - `it('joins dietary samples recorded together into one nutrition record')`: energy 520 kcal, carbohydrate 64 g, protein 22 g, fat 18 g with the same start, end and source give one sample `{ type: 'nutrition', values: { energy: 520, carbohydrate: 64, protein: 22, fat: 18 } }` with the energy sample's uuid; a protein sample at another time is its own record.
  - `it('asks for read access to component types, never a correlation')`: `HK_PERMISSIONS` contains systolic and diastolic, and no entry starts with `HKCorrelationTypeIdentifier`.

- [ ] **Step 2: Run** `npx jest src/__tests__/healthKitConvert.test.ts`. Expected: FAIL (modules missing).

- [ ] **Step 3: Implement** `hk/catalog.ts` and `hk/convert.ts` as specified. `startDate` may be a `Date` or an ISO string; convert with `new Date(x).getTime()`.

- [ ] **Step 4: Run** the test, then `npx jest` and `npx expo export --platform web`. Expected: PASS.

- [ ] **Step 5: Commit** the three files as "Turn HealthKit samples into the records the mapper reads".

---

### Task 4: HealthKit reader, anchors as change tokens

**Files:**
- Create: `apps/app/src/health/hk/reader.ts`
- Test: `apps/app/src/__tests__/healthKitReader.test.ts`

**Interfaces:**
- Consumes: `HK_READ_TYPES`, the converters (Task 3), `HealthConnectReader` and `runSync` from `engine.ts`.
- Produces:

```ts
/** The library functions the reader uses, so tests pass a fake. native.ios.ts passes the real ones. */
export type HealthKitApi = {
  queryQuantitySamples(id: string, o: { filter?: object; limit: number; ascending?: boolean; unit?: string }): Promise<readonly HkQuantity[]>;
  queryQuantitySamplesWithAnchor(id: string, o: { filter?: object; limit: number; anchor?: string; unit?: string }): Promise<{ samples: readonly HkQuantity[]; deletedSamples: readonly unknown[]; newAnchor: string }>;
  queryCategorySamples(id: string, o: { filter?: object; limit: number; ascending?: boolean }): Promise<readonly HkCategory[]>;
  queryCategorySamplesWithAnchor(id: string, o: { filter?: object; limit: number; anchor?: string }): Promise<{ samples: readonly HkCategory[]; deletedSamples: readonly unknown[]; newAnchor: string }>;
  queryCorrelationSamples(id: string, o: { filter?: object; limit: number; ascending?: boolean }): Promise<readonly HkCorrelation[]>;
  queryCorrelationSamplesWithAnchor(id: string, o: { filter?: object; limit: number; anchor?: string }): Promise<{ correlations: readonly HkCorrelation[]; deletedSamples: readonly unknown[]; newAnchor: string }>;
  queryWorkoutSamples(o: { filter?: object; limit: number; ascending?: boolean }): Promise<readonly WorkoutLike[]>;
  queryWorkoutSamplesWithAnchor(o: { filter?: object; limit: number; anchor?: string }): Promise<{ workouts: readonly WorkoutLike[]; deletedSamples: readonly unknown[]; newAnchor: string }>;
};
export type WorkoutLike = { toJSON(): HkWorkout; dispose?(): void };
export type HkToken = { anchors: Record<string, string | null>; floor: number };
export const PAGE_SIZE = 1000;
export function encodeToken(t: HkToken): string;
export function decodeToken(s: string | undefined): HkToken | null;  // null for missing or damaged
export function makeHealthKitReader(api: HealthKitApi, opts?: { now?: () => number; floorDays?: number }): HealthConnectReader;
```

  Behaviour:
  - `readRecords(type, startMs, endMs, pageToken)`: filter `{ date: { startDate: new Date(startMs), endDate: new Date(pageToken ? Number(pageToken) : endMs) } }`, `ascending: false`. Steps, ActiveCaloriesBurned, HeartRate, RestingHeartRate, HRV, Weight, BodyFat, LeanBodyMass, BloodGlucose, OxygenSaturation, RespiratoryRate and Vo2Max use `limit: PAGE_SIZE` and return `pageToken: String(oldest startDate ms)` when the page is full, else none. SleepSession, Nutrition (all four identifiers), BloodPressure and ExerciseSession read the window with `limit: 0` and no page token, so a night or a meal is never split across pages. Distance and TotalCaloriesBurned return `{ records: [] }`.
  - `getChanges(type, undefined)`: for each `query` identifier, an anchored query with `limit: 1` and filter `{ date: { startDate: new Date(now) } }`; returns `{ upserted: [], deleted: 0, nextToken: encodeToken({ anchors, floor: now - floorDays * DAY }), expired: false, hasMore: false }` (`floorDays` defaults to `BACKFILL_DAYS_WITH_HISTORY`).
  - `getChanges(type, token)`: for each identifier, an anchored query from its anchor with `limit: PAGE_SIZE` and filter `{ date: { startDate: new Date(floor) } }`. `hasMore` when any identifier filled its page; `deleted` sums `deletedSamples`; the next token keeps `floor`. A token that does not decode gives `expired: true` (the engine then reads a window again). SleepSession changes re-read sleep in `[earliest start - 12 h, latest end + 12 h]` with `queryCategorySamples` and return only the groups that contain a changed uuid.
  - Workouts: each proxy is `toJSON()`ed, then `dispose()`d.
  - `workoutTotals` resolves `{}` (workouts carry their own totals).

- [ ] **Step 1: Write the failing tests** with a fake `HealthKitApi` whose functions are `jest.fn()`s returning made-up samples.
  - `it('pages newest first and stops on a short page')`: steps with 1000 then 3 samples; the second call's filter `endDate` equals the first page's oldest start; the second result has no `pageToken`.
  - `it('reads sleep and nutrition windows whole')`: `limit: 0`, all four dietary identifiers queried, no `pageToken`.
  - `it('starts a token from now without reading history')`: no token, every anchored call has `limit: 1` and `startDate` equal to `now`; `decodeToken(nextToken)` gives the anchors returned and `floor === now - 90 * DAY`.
  - `it('changes are filtered to the token\'s floor')`: with a token, the anchored call has `anchor` from the token and `startDate === new Date(floor)`.
  - `it('follows every identifier and reports more when one page is full')`: Nutrition token, energy returns 1000 samples and protein 2; `hasMore` is true and both anchors move.
  - `it('treats a damaged token as expired')`: `getChanges('Steps', 'not json')` resolves `expired: true`.
  - `it('returns a whole night when one stage changes')`: the anchored query gives one REM sample, the window read gives the night's five stages, the result is one SleepSession with five stages.
  - `it('disposes workouts once read')`: each fake proxy's `dispose` was called after `toJSON`.
  - `it('runs a first sync and then changes through the engine')`: `runSync({ reader: makeHealthKitReader(fake), granted: new Set(['Steps']), backfillDays: 90, ... })` posts the backfilled steps; a second run with one new anchored sample posts exactly that sample and saves a token whose anchor is the fake's new anchor.

- [ ] **Step 2: Run** `npx jest src/__tests__/healthKitReader.test.ts`. Expected: FAIL.

- [ ] **Step 3: Implement** `hk/reader.ts` as specified, converting through Task 3's functions and returning them as `AnyRecord[]`.

- [ ] **Step 4: Run** the test, then `npx jest`. Expected: PASS.

- [ ] **Step 5: Commit** both files as "Read HealthKit with anchors in place of change tokens".

---

### Task 5: native.ios.ts and background delivery

**Files:**
- Create: `apps/app/src/health/native.ios.ts`
- Create: `apps/app/src/health/backgroundTask.ts` (the body of today's `background.android.ts`, unchanged)
- Modify: `apps/app/src/health/background.android.ts` (re-exports `backgroundTask.ts` and `BACKGROUND_RUN_MS = 8 * 60 * 1000`)
- Create: `apps/app/src/health/background.ios.ts`
- Modify: `apps/app/src/health/background.ts` (stub gains `BACKGROUND_RUN_MS = 8 * 60 * 1000`)
- Modify: `apps/app/src/health/service.ts` (`BACKGROUND_RUN_MS` comes from `./background` and is re-exported)
- Test: `apps/app/src/__tests__/healthKitNative.test.ts`, `apps/app/src/__tests__/healthBackground.test.ts` (imports move to `@/health/backgroundTask`)

**Interfaces:**
- Consumes: `makeHealthKitReader` (Task 4), `HK_PERMISSIONS`, `HK_READ_TYPES`, `HK_BACKGROUND_TYPES` (Task 3), the global mocks (Task 1).
- Produces (`native.ios.ts`): `export const healthConnect: HealthConnectNative` with `supported: true`, `platform: 'apple_health'`, `name: 'Apple Health'`, and
  - `availability()`: `isHealthDataAvailableAsync()` true gives `'available'`, else `'unavailable'`; a throw gives `'unavailable'`.
  - `initialize()`: `isProtectedDataAvailableAsync()` (false while the phone is locked).
  - `requestPermissions()`: `requestAuthorization({ toRead: HK_PERMISSIONS })` (no `toShare`), then `grants()`.
  - `grants()`: `getRequestStatusForAuthorization({ toRead: HK_PERMISSIONS })`; `unnecessary` gives `{ types: HK_READ_TYPES.map((t) => t.recordType), background: true, history: null }`, anything else `NO_GRANTS`.
  - `openSettings()`: `Linking.openURL('x-apple-health://')`, falling back to `Linking.openSettings()`.
  - `reader: makeHealthKitReader(<the library functions>)`.
- Produces (`background.ios.ts`): the same exports as `background.android.ts` plus `BACKGROUND_RUN_MS = 25_000` (HealthKit's wake keeps the app about 30 seconds). `registerBackgroundSync(minutes)` calls the shared one, then `configureBackgroundTypes([...HK_BACKGROUND_TYPES], UpdateFrequency.hourly)`, then subscribes once (`subscribeToChanges` for each type) to call the run that `defineBackgroundSync` stored. `defineBackgroundSync(run)` defines the shared task, stores `run`, and subscribes at once when `getRequestStatusForAuthorization` says `unnecessary` (a wake from a terminated app has to find its listener). `unregisterBackgroundSync()` removes the subscriptions, calls `clearBackgroundTypes()` and the shared unregister.

- [ ] **Step 1: Write the failing tests** in `healthKitNative.test.ts` (library from the global mock, `jest.mocked`):
  - `it('asks to read every type and to write none')`: `requestAuthorization` called once with an object whose only key is `toRead`, equal to `HK_PERMISSIONS`.
  - `it('reports every type once the sheet has been shown, and nothing before')`: request status 2 gives all record types, `background: true`, `history: null`; status 1 gives `NO_GRANTS`.
  - `it('initialize is false while protected data is unavailable')`.
  - `it('is unavailable when HealthKit is not on the device')`.
  - `it('names its platform')`: `platform === 'apple_health'`, `name === 'Apple Health'`.
  - `it('opens the Health app, or Settings when it cannot')`.
  - `it('registers hourly background delivery for the sent types and syncs on a change')`: after `defineBackgroundSync(run)` and `registerBackgroundSync(180)`, `configureBackgroundTypes` got `(HK_BACKGROUND_TYPES, 2)`; calling the callback given to `subscribeToChanges` calls `run`; a second `registerBackgroundSync` does not subscribe again.
  - `it('stops background delivery on disconnect')`: `clearBackgroundTypes` called and each subscription's `remove` called.
  - `it('stops a background run well inside iOS\'s 30 seconds')`: `BACKGROUND_RUN_MS` from `@/health/background.ios` is at most 25000.

- [ ] **Step 2: Run** `npx jest src/__tests__/healthKitNative.test.ts src/__tests__/healthBackground.test.ts`. Expected: the new suite FAILS.

- [ ] **Step 3: Implement** the files above. `native.ios.ts` imports from `@kingstinct/react-native-healthkit` by name (`isHealthDataAvailableAsync`, `isProtectedDataAvailableAsync`, `requestAuthorization`, `getRequestStatusForAuthorization`, the eight query functions, `AuthorizationRequestStatus`); `background.ios.ts` adds `configureBackgroundTypes`, `clearBackgroundTypes`, `subscribeToChanges`, `UpdateFrequency`.

- [ ] **Step 4: Run** `npx jest`, `npm run typecheck`, `npx expo export --platform web` (and confirm with `grep -r "react-native-healthkit" dist/ ; test $? -eq 1` that the web bundle does not contain it). Expected: PASS.

- [ ] **Step 5: Commit** the listed files as "Apple Health on iPhone, with background delivery".

---

### Task 6: Screens name Apple Health on iPhone

**Files:**
- Modify: `apps/app/src/screens/HealthConnectCard.tsx`
- Modify: `apps/app/src/screens/HealthConnectPrivacyScreen.tsx`
- Modify: `apps/app/src/screens/SetupScreen.tsx` (line 256 to 257)
- Modify: `apps/app/src/health/hooks.ts` (`useHealthConnectAutoSync` runs on `ios` too)
- Modify: `apps/app/src/app/_layout.tsx` (the privacy screen title)
- Test: `apps/app/src/__tests__/HealthConnectCard.test.tsx`, `SetupScreen.test.tsx`, and a new `apps/app/src/__tests__/HealthPrivacyScreen.test.tsx`

**Interfaces:**
- Consumes: `phoneHealth()` from `@/health/service` (Task 2), `HK_READ_TYPES` (Task 3).
- Produces: `HealthConnectCard` renders the phone's own card for `phoneHealth().platform` when `phoneHealth().supported` (this replaces its `Platform.OS !== 'android'` test; `SetupScreen` and the privacy screen use `phoneHealth()` the same way) (header title and `StatusLight` prefix the platform's name, server light and last sync read from `data.health[platform]` and `data.status[platform]`), and an information card for each other platform in `['apple_health', 'health_connect']` that has a server light ("Sent by the healthsync app on an iPhone. Apple Health is not on this device, so connect or disconnect it in the app on that iPhone." and the existing Android sentence). Android copy is unchanged.

  iPhone copy, exactly:
  - Intro: `Steps, heart rate, HRV, sleep, workouts, weight, blood pressure, glucose and more, from the apps and devices that share with Apple Health on this iPhone.`
  - Button: `Connect Apple Health`.
  - Explanation before Continue: `Apple Health will ask which types healthsync may read. Every one is optional. healthsync only reads; it never writes or deletes. New records go to your own healthsync server, starting with the last 90 days, and after that only what is new.`
  - Connected feedback: `Connected. The first sync reads the last 90 days, which can take several minutes.`
  - Where to change access (in place of the allowed and not allowed lines): `Apple Health does not tell apps what you allowed. To change it, open Settings, then Health, then Data Access and Devices, then healthsync.`
  - Background line: `Syncs when you open the app, and in the background when Apple Health has new data. iOS decides how often.`
  - Disconnect confirm: `Disconnect Apple Health?` / `healthsync stops reading Apple Health on this iPhone. Data already sent stays on your server.`; disconnected notice: `Disconnected. healthsync no longer reads Apple Health. To take back its access too, open Settings, then Health, then Data Access and Devices, then healthsync.`
  - No availability store buttons on iPhone; unavailable says `Apple Health is not available on this device.`
  - Privacy screen on iPhone: title `Apple Health and your privacy`, subtitle `healthsync only reads from Apple Health. It never writes, changes or deletes anything there.`, the list from `HK_READ_TYPES`, no "Past data" or "Background access" items, the "Your choice" text names Settings, then Health, then Data Access and Devices, then healthsync. The screen title in `_layout.tsx` follows `Platform.OS`.

- [ ] **Step 1: Write the failing tests** (set `Platform.OS = 'ios'` as the card test already does for `android`, and give `setHealthConnectDeps` a native with `platform: 'apple_health'`, `name: 'Apple Health'`, the way the existing card test builds its deps).
  - `it('the iPhone card names no allowed types and says where to change access')`: enabled state with every type granted; screen has `Apple Health`, the Settings sentence and the background line; `queryByText(/Allowed to read/)` and `queryByText(/Not allowed to read/)` are null; no `Health Connect` text.
  - `it('connects Apple Health after the explanation')`: press `Connect Apple Health`, then `Continue`; `connectHealthConnect` and `syncHealthConnect('connect')` called; the 90-day feedback shows.
  - `it('shows an Android phone\'s data on an iPhone as information only')`: `data.health.health_connect` set gives the Android information card with no Connect button.
  - Existing Android card tests still pass unchanged.
  - `SetupScreen.test.tsx` `it('offers Apple Health in the source step on iPhone')`: with `Platform.OS = 'ios'` the step shows `Connect Apple Health`.
  - `HealthPrivacyScreen.test.tsx`: on `ios` it shows `Apple Health and your privacy` and the HRV SDNN reason, not `Past data`; on `android` it shows `Health Connect and your privacy` and `Past data`.

- [ ] **Step 2: Run** `npx jest src/__tests__/HealthConnectCard.test.tsx src/__tests__/SetupScreen.test.tsx src/__tests__/HealthPrivacyScreen.test.tsx`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** Split `AndroidCard` into a `PhoneCard` that takes its copy from a per-platform table (`'apple_health'` and `'health_connect'` keys, Android values copied from today's strings) and hides the allowed lines on `apple_health`. Keep visible text the Android e2e test matches (`Connect Health Connect`, `Continue`, `Last sync`, `Sync now`) identical.

- [ ] **Step 4: Run** `npx jest`, `npm run lint`, `npm run format:check`, `npx expo export --platform web`. Expected: PASS.

- [ ] **Step 5: Commit** the listed files as "Apple Health card, setup step and privacy screen on iPhone".

---

### Task 7: iPhone simulator CI job

**Files:**
- Create: `.github/workflows/ios.yml`
- Create: `apps/app/scripts/ios-e2e/signed-in.yaml` (Maestro flow)
- Create: `apps/app/scripts/ios-e2e/run.sh`
- Create: `apps/app/scripts/ios-e2e/check_server.py`
- Modify: `apps/app/README.md` (an "iPhone simulator test" section), `CLAUDE.md` (one line under `.github/workflows/`)

**Interfaces:**
- Consumes: `apps/app/scripts/android-e2e/server.py` (unchanged; prints `READY http://localhost:<port>`; account `test.owner@example.com`, password `made up test passphrase`, name `Testy Owner`), the test-only http allowance (Task 1), the iPhone card copy (Task 6).
- Produces: a `pull_request` job on `paths: ["apps/app/**", ".github/workflows/ios.yml"]` that fails when the simulator build cannot launch, sign in, show the Apple Health card or connect it.

  `ios.yml`, job `simulator`, `runs-on: macos-latest`, `timeout-minutes: 75`, `working-directory: apps/app`, env `EXPO_PUBLIC_API_URL: http://localhost:8099`, `HEALTHSYNC_ALLOW_HTTP_FOR_TESTS: "1"`, `APP: ios/build/Build/Products/Release-iphonesimulator/healthsync.app`. Steps in order:
  1. `actions/checkout@v7`, `actions/setup-node@v7` (lts, npm cache on `apps/app/package-lock.json`), `actions/setup-python@v7` 3.12, `maxim-lobanov/setup-xcode@v1` with `xcode-version: latest-stable`.
  2. `pip install -q -e "../..[dev]"`.
  3. `actions/cache/restore@v6` of `apps/app/ios/build/Build/Products/Release-iphonesimulator` keyed like the Android job (`release-sim-...` with the same `hashFiles` list plus `.github/workflows/ios.yml`).
  4. On a miss: `npm ci`, `CI=1 npx expo prebuild --platform ios --no-install`, `cd ios && pod install`, then `xcodebuild -workspace ios/healthsync.xcworkspace -scheme healthsync -configuration Release -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' -derivedDataPath ios/build CODE_SIGN_IDENTITY=- ONLY_ACTIVE_ARCH=YES build | tail -200`, then `actions/cache/save@v6`.
  5. `codesign -d --entitlements :- "$APP" | grep -q com.apple.developer.healthkit` (ad hoc simulator signing must embed the entitlement, or HealthKit refuses the app).
  6. `scripts/ios-e2e/run.sh "$APP"`.
  7. `actions/upload-artifact@v7` `if: always()` with `apps/app/ios-test`.

  `run.sh "$APP"` (bash, `set -euo pipefail`, output in `${OUT:-ios-test}`):
  - Pick the newest available iPhone: `xcrun simctl list devices available -j` parsed with `python3 -I -c`, first device whose name starts with `iPhone` in the highest iOS runtime; `xcrun simctl boot`, `xcrun simctl bootstatus "$UDID" -b`, `xcrun simctl install "$UDID" "$APP"`.
  - Start `python scripts/android-e2e/server.py --dir "$OUT/server" --port 8099` in the background, wait up to 120 s for `READY` in its log, stop it on exit (`trap`).
  - Install Maestro (`curl -fsSL https://get.maestro.mobile.dev | bash`, add `$HOME/.maestro/bin` to `PATH`).
  - `maestro --device "$UDID" test scripts/ios-e2e/signed-in.yaml --test-output-dir "$OUT/maestro"` (check `maestro --help` for the flag spelling of the installed version).
  - `python scripts/ios-e2e/check_server.py "$OUT/server"`.
  - On any failure: `xcrun simctl io "$UDID" screenshot "$OUT/failed.png"` and `xcrun simctl spawn "$UDID" log show --last 10m --predicate 'process == "healthsync"' > "$OUT/app.log"`.

  `signed-in.yaml` (appId `ai.greenmountainsystems.healthsync`), each step a Maestro command:
  - `launchApp` with `clearState: true`; `takeScreenshot: launched`.
  - `tapOn: "Sign in"`; the system alert `tapOn: "Continue"` (ASWebAuthenticationSession asks to use localhost); `tapOn: "Email"` then `inputText: "test.owner@example.com"`; `tapOn: "Password"` then `inputText: "made up test passphrase"`; `tapOn: "Sign in"` (the page's button, `index: 1` if two match); `extendedWaitUntil` visible `Hello, Testy` with `timeout: 60000`; `takeScreenshot: home`.
  - `tapOn: "More"`, `tapOn: "Connections"`, `scrollUntilVisible` `Apple Health`; `assertVisible: "Connect Apple Health"`; `assertNotVisible: "Connect Health Connect"`; `takeScreenshot: connections`.
  - `tapOn: "Connect Apple Health"`, `tapOn: "Continue"`; on Apple's sheet `tapOn: "Turn On All"` then `tapOn: "Allow"`; `extendedWaitUntil` visible text matching `.*Last sync.*` with `timeout: 90000`; `takeScreenshot: connected`.

  `check_server.py DIR` (`python -I`, reads `DIR/healthsync.sqlite` read only): exits 1 with a sentence unless `oauth_grants` has a row with `client_id = 'healthsync-app'` and `kind = 'refresh'`, and `sync_state` has a row with `source = 'apple_health'` and `last_success` not null (the simulator's Health store is empty, so the first sync sends one empty batch, which marks it).

- [ ] **Step 1: Write the checks first.** Create `check_server.py` and run it against a fresh server folder before any app sync: `python apps/app/scripts/android-e2e/server.py --dir /tmp/claude-1001/s/675138234195/scratchpad/ios-srv --port 8099 &`, wait for `READY`, then `python -I apps/app/scripts/ios-e2e/check_server.py /tmp/claude-1001/s/675138234195/scratchpad/ios-srv`. Expected: exit 1, "no sign-in for the app". Stop the server.

- [ ] **Step 2: Write** `ios.yml`, `run.sh` (`chmod +x`), `signed-in.yaml`, and the README and CLAUDE.md lines. Lint locally: `bash -n apps/app/scripts/ios-e2e/run.sh`, `python -c "import yaml,sys;[yaml.safe_load(open(f)) for f in sys.argv[1:]]" .github/workflows/ios.yml` (and `list(yaml.safe_load_all(...))` for the Maestro file, which has two documents), `ruff check apps/app/scripts/ios-e2e`.

- [ ] **Step 3: Run it on GitHub.** This machine cannot run Xcode. Push the branch (only when the owner asks) or have the owner open the pull request; the `iOS` workflow must go green. Expected artifacts: `launched.png`, `home.png`, `connections.png`, `connected.png`. If step 5 (entitlements) fails, the build needs `CODE_SIGN_ENTITLEMENTS` honoured for ad hoc signing; fix there, not by skipping the check.

- [ ] **Step 4: Confirm** `.github/workflows/android.yml` is still green on the same pull request (the new native dependencies are linked into the Android build too).

- [ ] **Step 5: Commit** the listed files as "Test the iPhone build on a simulator in CI".
