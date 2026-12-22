import * as HealthKit from '@kingstinct/react-native-healthkit';
import { Linking } from 'react-native';

import { memoryBackend } from '@/auth/tokenStore';
import type { HealthConnectReader } from '@/health/engine';
import { HK_BACKGROUND_TYPES, HK_PERMISSIONS, HK_READ_TYPES } from '@/health/hk/catalog';
import { healthConnect } from '@/health/native.ios';
import { NO_GRANTS } from '@/health/native.types';
import { setHealthConnectDeps, syncHealthConnect } from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';

const hk = jest.mocked(HealthKit);

beforeEach(() => jest.clearAllMocks());
afterEach(() => {
  setHealthConnectDeps(null);
  // Back to the global mock's defaults (jest.setup.ts), which clearAllMocks leaves as set.
  hk.isHealthDataAvailableAsync.mockResolvedValue(false);
  hk.isProtectedDataAvailableAsync.mockResolvedValue(true);
  hk.getRequestStatusForAuthorization.mockResolvedValue(1);
});

describe('Apple Health on iPhone', () => {
  it('asks to read every type and to write none', async () => {
    await healthConnect.requestPermissions();
    expect(hk.requestAuthorization).toHaveBeenCalledTimes(1);
    const asked = hk.requestAuthorization.mock.calls[0]![0];
    expect(Object.keys(asked)).toEqual(['toRead']);
    expect(asked.toRead).toEqual(HK_PERMISSIONS);
  });

  it('reports every type once the sheet has been shown, and nothing before', async () => {
    hk.getRequestStatusForAuthorization.mockResolvedValueOnce(2);
    expect(await healthConnect.grants()).toEqual({
      types: HK_READ_TYPES.map((t) => t.recordType),
      background: true,
      history: null,
    });
    expect(hk.getRequestStatusForAuthorization).toHaveBeenCalledWith({ toRead: HK_PERMISSIONS });

    hk.getRequestStatusForAuthorization.mockResolvedValueOnce(1);
    expect(await healthConnect.grants()).toEqual(NO_GRANTS);
  });

  it('reports what the sheet gave after asking', async () => {
    hk.getRequestStatusForAuthorization.mockResolvedValueOnce(2);
    const grants = await healthConnect.requestPermissions();
    expect(grants.types).toHaveLength(HK_READ_TYPES.length);
    // Never false, so the service reads the 90 days back.
    expect(grants.history).toBeNull();
  });

  it('initialize is false while protected data is unavailable', async () => {
    hk.isProtectedDataAvailableAsync.mockResolvedValueOnce(false);
    expect(await healthConnect.initialize()).toBe(false);
    hk.isProtectedDataAvailableAsync.mockResolvedValueOnce(true);
    expect(await healthConnect.initialize()).toBe(true);
  });

  it('is unavailable when HealthKit is not on the device', async () => {
    hk.isHealthDataAvailableAsync.mockResolvedValueOnce(false);
    expect(await healthConnect.availability()).toBe('unavailable');
    hk.isHealthDataAvailableAsync.mockRejectedValueOnce(new Error('no HealthKit'));
    expect(await healthConnect.availability()).toBe('unavailable');
    hk.isHealthDataAvailableAsync.mockResolvedValueOnce(true);
    expect(await healthConnect.availability()).toBe('available');
  });

  it('names its platform', () => {
    expect(healthConnect.supported).toBe(true);
    expect(healthConnect.platform).toBe('apple_health');
    expect(healthConnect.name).toBe('Apple Health');
  });

  it('opens the Health app, or Settings when it cannot', async () => {
    const openURL = jest.spyOn(Linking, 'openURL').mockResolvedValueOnce(undefined);
    const openSettings = jest.spyOn(Linking, 'openSettings').mockResolvedValue(undefined);
    healthConnect.openSettings();
    await Promise.resolve();
    expect(openURL).toHaveBeenCalledWith('x-apple-health://');
    expect(openSettings).not.toHaveBeenCalled();

    openURL.mockRejectedValueOnce(new Error('cannot open'));
    healthConnect.openSettings();
    await new Promise<void>((r) => setImmediate(r));
    expect(openSettings).toHaveBeenCalledTimes(1);
  });

  it('reads through the library', async () => {
    hk.queryQuantitySamples.mockResolvedValueOnce([]);
    await healthConnect.reader.readRecords('Steps', 0, 1000);
    expect(hk.queryQuantitySamples).toHaveBeenCalledWith(
      'HKQuantityTypeIdentifierStepCount',
      expect.objectContaining({ unit: 'count' }),
    );
  });
});

type BackgroundIos = typeof import('@/health/background.ios');

/** A fresh copy of background.ios.ts and the library mock it sees, so module state starts over. */
function loadBackground(): { bg: BackgroundIos; lib: jest.Mocked<typeof HealthKit> } {
  let bg!: BackgroundIos;
  let lib!: jest.Mocked<typeof HealthKit>;
  jest.isolateModules(() => {
    /* eslint-disable @typescript-eslint/no-require-imports */
    lib = jest.mocked(require('@kingstinct/react-native-healthkit'));
    bg = require('@/health/background.ios');
    /* eslint-enable @typescript-eslint/no-require-imports */
  });
  return { bg, lib };
}

const flush = () => new Promise<void>((r) => setImmediate(r));

describe('Apple Health in the background', () => {
  it('registers hourly background delivery for the sent types and syncs on a change', async () => {
    const { bg, lib } = loadBackground();
    const run = jest.fn(async () => true);
    bg.defineBackgroundSync(run);
    await flush();
    expect(lib.subscribeToChanges).not.toHaveBeenCalled(); // not allowed yet

    await bg.registerBackgroundSync(180);
    expect(lib.configureBackgroundTypes).toHaveBeenCalledWith(
      HK_BACKGROUND_TYPES,
      lib.UpdateFrequency.hourly,
    );
    expect(lib.UpdateFrequency.hourly).toBe(2);
    const subscribed = lib.subscribeToChanges.mock.calls.map((c) => c[0]);
    expect(subscribed).toEqual(HK_BACKGROUND_TYPES);
    // Subscribed after configuring, which drops any callback set before it.
    expect(lib.configureBackgroundTypes.mock.invocationCallOrder[0]!).toBeLessThan(
      lib.subscribeToChanges.mock.invocationCallOrder[0]!,
    );

    const onChange = lib.subscribeToChanges.mock.calls[0]![1];
    onChange({ typeIdentifier: 'HKQuantityTypeIdentifierStepCount' });
    expect(run).toHaveBeenCalledTimes(1);

    await bg.registerBackgroundSync(15);
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(HK_BACKGROUND_TYPES.length);
    expect(lib.configureBackgroundTypes).toHaveBeenCalledTimes(1);
  });

  it('listens at once when already allowed, so a wake from a closed app finds its listener', async () => {
    const { bg, lib } = loadBackground();
    lib.getRequestStatusForAuthorization.mockResolvedValueOnce(2);
    const run = jest.fn(async () => true);
    bg.defineBackgroundSync(run);
    await flush();
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(HK_BACKGROUND_TYPES.length);
    lib.subscribeToChanges.mock.calls[0]![1]({ typeIdentifier: 'HKWorkoutTypeIdentifier' });
    expect(run).toHaveBeenCalledTimes(1);

    // Configuring drops the library's callbacks, so the old listeners go first and new ones follow.
    const first = lib.subscribeToChanges.mock.results.map((r) => r.value as { remove: jest.Mock });
    await bg.registerBackgroundSync(180);
    for (const s of first) {
      expect(s.remove).toHaveBeenCalledTimes(1);
      expect(s.remove.mock.invocationCallOrder[0]!).toBeLessThan(
        lib.configureBackgroundTypes.mock.invocationCallOrder[0]!,
      );
    }
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(2 * HK_BACKGROUND_TYPES.length);
  });

  it('stops background delivery on disconnect', async () => {
    const { bg, lib } = loadBackground();
    bg.defineBackgroundSync(jest.fn(async () => true));
    await bg.registerBackgroundSync(180);
    const subs = lib.subscribeToChanges.mock.results.map((r) => r.value as { remove: jest.Mock });
    expect(subs).toHaveLength(HK_BACKGROUND_TYPES.length);

    await bg.unregisterBackgroundSync();
    expect(lib.clearBackgroundTypes).toHaveBeenCalledTimes(1);
    for (const s of subs) expect(s.remove).toHaveBeenCalledTimes(1);

    // Connecting again sets it all up again.
    await bg.registerBackgroundSync(180);
    expect(lib.configureBackgroundTypes).toHaveBeenCalledTimes(2);
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(2 * HK_BACKGROUND_TYPES.length);
  });

  it("stops a background run well inside iOS's 30 seconds", async () => {
    hk.isHealthDataAvailableAsync.mockResolvedValue(true);
    hk.getRequestStatusForAuthorization.mockResolvedValue(2);
    const NOW = Date.UTC(2026, 11, 8, 12, 0);
    const clock = { now: NOW };
    const steps = Array.from({ length: 2500 }, (_, i) => ({
      startTime: new Date(NOW - (i + 1) * 60_000).toISOString(),
      endTime: new Date(NOW - i * 60_000).toISOString(),
      count: 5,
      metadata: { id: `s${i}` },
    }));
    const reader: HealthConnectReader = {
      readRecords: async (type) => ({ records: type === 'Steps' ? steps : [] }),
      getChanges: async () => ({
        upserted: [],
        deleted: 0,
        nextToken: 'tok',
        expired: false,
        hasMore: false,
      }),
      workoutTotals: async () => ({}),
    };
    // Each batch takes 21 seconds: past the iPhone limit, far inside Android's 8 minutes.
    const POST = jest.fn(async (_p: string, init: { body: { samples: unknown[] } }) => {
      clock.now += 21_000;
      return {
        data: {
          platform: 'apple_health',
          received: init.body.samples.length,
          stored: init.body.samples.length,
          duplicates: 0,
          rejected: [],
          stored_by_type: {},
          glucose_readings_added: 0,
          blood_pressure_added: 0,
        },
        response: new Response('{}', { status: 200 }),
      };
    });
    const storage = new HealthConnectStorage(memoryBackend());
    await storage.setEnabled(true);
    setHealthConnectDeps({
      native: { ...healthConnect, reader },
      storage,
      api: () => ({ POST }) as never,
      signedIn: async () => true,
      appVersion: '0.2.0',
      registerBackground: async () => undefined,
      backgroundEvery: async () => null,
      unregisterBackground: async () => undefined,
      now: () => clock.now,
    });

    const { report } = await syncHealthConnect('background');
    expect(report).toMatchObject({ ok: true, more: true, batches: 1 });
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it('skips a run quietly while the phone is locked', async () => {
    hk.isHealthDataAvailableAsync.mockResolvedValue(true);
    hk.isProtectedDataAvailableAsync.mockResolvedValue(false);
    const storage = new HealthConnectStorage(memoryBackend());
    await storage.setEnabled(true);
    const POST = jest.fn();
    setHealthConnectDeps({
      native: healthConnect,
      storage,
      api: () => ({ POST }) as never,
      signedIn: async () => true,
      appVersion: '0.2.0',
      registerBackground: async () => undefined,
      backgroundEvery: async () => null,
      unregisterBackground: async () => undefined,
      now: Date.now,
    });
    const { report, skipped } = await syncHealthConnect('background');
    expect(report).toBeNull();
    expect(skipped).toBe('Apple Health did not start.');
    expect(await storage.lastReport()).toBeNull();
    expect(POST).not.toHaveBeenCalled();
  });
});
