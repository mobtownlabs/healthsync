import * as HealthKit from '@kingstinct/react-native-healthkit';
import { AppState, Linking } from 'react-native';

import { ApiError } from '@/api/client';
import { memoryBackend } from '@/auth/tokenStore';
import type { HealthConnectReader } from '@/health/engine';
import { HK_BACKGROUND_TYPES, HK_PERMISSIONS, HK_READ_TYPES } from '@/health/hk/catalog';
import { makeAppleHealth } from '@/health/native.ios';
import { NO_GRANTS } from '@/health/native.types';
import { getHealthConnectState, setHealthConnectDeps, syncHealthConnect } from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';

const hk = jest.mocked(HealthKit);

/** A fresh module with its own store, so what one test's sheet answered stays in that test. */
let healthConnect = makeAppleHealth(memoryBackend());

beforeEach(() => {
  jest.clearAllMocks();
  healthConnect = makeAppleHealth(memoryBackend());
});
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
    const grants = await healthConnect.requestPermissions();
    expect(grants.types).toHaveLength(HK_READ_TYPES.length);
    // Never false, so the service reads the 90 days back.
    expect(grants.history).toBeNull();
  });

  it('remembers that the sheet was answered, though the status still says to ask', async () => {
    // The status right after Allow can still be shouldRequest (seen on the simulator in CI).
    const store = memoryBackend();
    const phone = makeAppleHealth(store);
    hk.getRequestStatusForAuthorization.mockResolvedValue(1);
    const all = { types: HK_READ_TYPES.map((t) => t.recordType), background: true, history: null };
    expect(await phone.requestPermissions()).toEqual(all);
    expect(await phone.grants()).toEqual(all);
    // And at the next launch.
    expect(await makeAppleHealth(store).grants()).toEqual(all);
    // Another phone, or after the app's data is gone, has not been asked.
    expect(await makeAppleHealth(memoryBackend()).grants()).toEqual(NO_GRANTS);
  });

  describe('after the app was deleted and installed again', () => {
    /** The keychain outlives the app, so a new install finds the last one's values there. */
    async function keychainFromLastInstall() {
      const store = memoryBackend();
      await store.setItem('healthsync.appleHealth.asked', '1');
      const storage = new HealthConnectStorage(store);
      await storage.setEnabled(true);
      await storage.set('Steps', { token: 'anchors', syncedAt: 1 });
      await storage.set('Weight', {
        token: 'anchors',
        syncedAt: 1,
        pending: { mode: 'backfill', before: 5 },
      });
      return { store, storage };
    }
    const marker = (installed: boolean) => {
      const m: { installed: boolean; exists: jest.Mock; create: jest.Mock } = {
        installed,
        exists: jest.fn(async () => m.installed),
        create: jest.fn(async () => {
          m.installed = true;
        }),
      };
      return m;
    };

    it('asks again and starts over when the install marker is missing', async () => {
      const { store, storage } = await keychainFromLastInstall();
      const install = marker(false);
      const phone = makeAppleHealth(store, install);
      // iOS removed the app's HealthKit access with the app, so the status says to ask.
      hk.getRequestStatusForAuthorization.mockResolvedValue(1);
      expect(await phone.grants()).toEqual(NO_GRANTS);
      expect(await storage.get('Steps')).toBeNull();
      expect(await storage.get('Weight')).toBeNull();
      expect(await storage.isEnabled()).toBe(false);
      expect(await store.getItem('healthsync.appleHealth.asked')).toBeNull();
      expect(install.create).toHaveBeenCalledTimes(1);

      // Asked again, the sheet's answer counts once more, and the next launch keeps it.
      expect((await phone.requestPermissions()).types).toHaveLength(HK_READ_TYPES.length);
      expect((await makeAppleHealth(store, install).grants()).types).toHaveLength(
        HK_READ_TYPES.length,
      );
    });

    it('keeps everything when the app was only opened again', async () => {
      const { store, storage } = await keychainFromLastInstall();
      const install = marker(true);
      const phone = makeAppleHealth(store, install);
      hk.getRequestStatusForAuthorization.mockResolvedValue(1);
      expect((await phone.grants()).types).toHaveLength(HK_READ_TYPES.length);
      expect(await storage.get('Steps')).toEqual({ token: 'anchors', syncedAt: 1 });
      expect(await storage.isEnabled()).toBe(true);
      expect(install.create).not.toHaveBeenCalled();
    });

    it('shows Apple Health as not connected, and a sync skips, before anything else reads', async () => {
      const { store, storage } = await keychainFromLastInstall();
      hk.isHealthDataAvailableAsync.mockResolvedValue(true);
      hk.getRequestStatusForAuthorization.mockResolvedValue(1);
      const POST = jest.fn();
      setHealthConnectDeps({
        native: makeAppleHealth(store, marker(false)),
        storage,
        api: () => ({ POST }) as never,
        signedIn: async () => true,
        account: async () => '1',
        appVersion: '0.2.0',
        registerBackground: async () => undefined,
        backgroundEvery: async () => null,
        unregisterBackground: async () => undefined,
        runsInBackground: () => false,
        now: Date.now,
      });
      const state = await getHealthConnectState();
      expect(state.enabled).toBe(false);
      expect(state.grants).toEqual(NO_GRANTS);
      expect(await syncHealthConnect('open')).toEqual({
        report: null,
        skipped: 'Apple Health is not connected.',
      });
      expect(POST).not.toHaveBeenCalled();
    });
  });

  it('connects nothing when asking fails, or HealthKit says the request did not go through', async () => {
    hk.requestAuthorization.mockRejectedValueOnce(new Error('Authorization session timed out'));
    await expect(healthConnect.requestPermissions()).rejects.toThrow('timed out');
    expect(await healthConnect.grants()).toEqual(NO_GRANTS);

    hk.requestAuthorization.mockResolvedValueOnce(false);
    expect(await healthConnect.requestPermissions()).toEqual(NO_GRANTS);
    expect(await healthConnect.grants()).toEqual(NO_GRANTS);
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

  it('counts nothing as allowed while the request status is unknown', async () => {
    hk.getRequestStatusForAuthorization.mockResolvedValueOnce(0);
    expect(await healthConnect.grants()).toEqual(NO_GRANTS);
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
function loadBackground(): {
  bg: BackgroundIos;
  lib: jest.Mocked<typeof HealthKit>;
  keychain: {
    setItemAsync(k: string, v: string): Promise<void>;
    deleteItemAsync(k: string): Promise<void>;
  };
  /** Marks this install as having run before, so the keychain is kept. */
  installed(): Promise<void>;
} {
  let bg!: BackgroundIos;
  let lib!: jest.Mocked<typeof HealthKit>;
  let keychain!: ReturnType<typeof loadBackground>['keychain'];
  let fs!: typeof import('expo-file-system');
  jest.isolateModules(() => {
    /* eslint-disable @typescript-eslint/no-require-imports */
    lib = jest.mocked(require('@kingstinct/react-native-healthkit'));
    bg = require('@/health/background.ios');
    keychain = require('expo-secure-store');
    fs = require('expo-file-system');
    /* eslint-enable @typescript-eslint/no-require-imports */
  });
  const installed = () => new fs.File(fs.Paths.document, 'healthsync-installed').write('1');
  return { bg, lib, keychain, installed };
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

  it('listens at load once the sheet was answered, though the status still says to ask', async () => {
    const { bg, lib, keychain, installed } = loadBackground();
    await installed();
    await keychain.setItemAsync('healthsync.appleHealth.asked', '1');
    try {
      lib.getRequestStatusForAuthorization.mockResolvedValue(1);
      bg.defineBackgroundSync(jest.fn(async () => true));
      await flush();
      expect(lib.subscribeToChanges).toHaveBeenCalledTimes(HK_BACKGROUND_TYPES.length);
    } finally {
      // The keychain mock is shared by every copy of the modules.
      await keychain.deleteItemAsync('healthsync.appleHealth.asked');
    }
  });

  it('listens again even when configuring fails', async () => {
    const { bg, lib } = loadBackground();
    lib.configureBackgroundTypes.mockRejectedValueOnce(new Error('no entitlement'));
    await expect(bg.registerBackgroundSync(180)).rejects.toThrow('no entitlement');
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(HK_BACKGROUND_TYPES.length);
  });

  it('listens for the other types when one cannot be observed', async () => {
    const { bg, lib } = loadBackground();
    lib.subscribeToChanges.mockImplementationOnce(() => {
      throw new Error('unknown type');
    });
    await bg.registerBackgroundSync(180);
    expect(lib.subscribeToChanges).toHaveBeenCalledTimes(HK_BACKGROUND_TYPES.length);
    const subs = lib.subscribeToChanges.mock.results
      .filter((r) => r.type === 'return')
      .map((r) => r.value as { remove: jest.Mock });
    expect(subs).toHaveLength(HK_BACKGROUND_TYPES.length - 1);
    await bg.unregisterBackgroundSync();
    for (const sub of subs) expect(sub.remove).toHaveBeenCalledTimes(1);
  });

  it('a failed sync after a change is not left unhandled', async () => {
    const { bg, lib } = loadBackground();
    const unhandled = jest.fn();
    process.on('unhandledRejection', unhandled);
    try {
      const run = jest.fn(async (): Promise<boolean> => {
        throw new Error('sync failed');
      });
      bg.defineBackgroundSync(run);
      await bg.registerBackgroundSync(180);
      lib.subscribeToChanges.mock.calls[0]![1]({ typeIdentifier: 'HKWorkoutTypeIdentifier' });
      await flush();
      await flush();
      expect(run).toHaveBeenCalledTimes(1);
      expect(unhandled).not.toHaveBeenCalled();
    } finally {
      process.off('unhandledRejection', unhandled);
    }
  });

  it('counts the app as in the background unless it is on screen', () => {
    const { bg } = loadBackground();
    // react-native reads AppState when it is used, from the outer registry, so that is the one set.
    const original = Object.getOwnPropertyDescriptor(AppState, 'currentState')!;
    try {
      for (const [value, background] of [
        ['active', false],
        ['inactive', false],
        ['background', true],
        ['unknown', true],
      ] as const) {
        Object.defineProperty(AppState, 'currentState', { value, configurable: true });
        // Whatever the reason the run started for.
        expect(bg.runsInBackground('background')).toBe(background);
        expect(bg.runsInBackground('manual')).toBe(background);
      }
    } finally {
      Object.defineProperty(AppState, 'currentState', original);
    }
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
      account: async () => '1',
      appVersion: '0.2.0',
      registerBackground: async () => undefined,
      backgroundEvery: async () => null,
      unregisterBackground: async () => undefined,
      runsInBackground: () => true,
      now: Date.now,
    });
    const { report, skipped } = await syncHealthConnect('background');
    expect(report).toBeNull();
    expect(skipped).toBe('Apple Health did not start.');
    expect(await storage.lastReport()).toBeNull();
    expect(POST).not.toHaveBeenCalled();
  });

  it("stops a background run well inside iOS's 30 seconds", async () => {
    const { clock, POST } = await iphoneSync({ steps: 2500, background: true });
    const { report } = await syncHealthConnect('background');
    expect(report).toMatchObject({ ok: true, more: true, batches: 1 });
    expect(POST).toHaveBeenCalledTimes(1);
    expect(clock.now).toBeGreaterThan(NOW);
  });

  it('a sync that starts on a change while the app is open runs and retries like Sync now', async () => {
    const { POST, ok } = await iphoneSync({ steps: 2500, background: false });
    let offline = true;
    POST.mockImplementation(async (path, init) => {
      if (offline) {
        offline = false;
        throw new ApiError('Offline', 0, 'offline');
      }
      return ok(path, init);
    });
    const observed = syncHealthConnect('background');
    while (POST.mock.calls.length < 1) await flush();
    await flush();
    // Sync now joins the run under way and ends its pause before the retry.
    const tapped = syncHealthConnect('manual');
    const { report } = await tapped;
    expect(await observed).toEqual({ report, skipped: null });
    // Three batches of 1000, 63 seconds in all, after one failed try.
    expect(report).toMatchObject({ ok: true, batches: 3, sent: 2500 });
    expect(report?.more).toBeFalsy();
    expect(POST).toHaveBeenCalledTimes(4);
  });

  it('a sync in the open app stops in time once the app goes to the background', async () => {
    const { POST, ok, app } = await iphoneSync({ steps: 5000, background: false });
    POST.mockImplementation(async (path, init) => {
      app.background = true; // the person leaves the app during the first batch
      return ok(path, init);
    });
    const { report } = await syncHealthConnect('manual');
    expect(report).toMatchObject({ ok: true, more: true, batches: 2 });
  });
});

const NOW = Date.UTC(2026, 11, 8, 12, 0);

/**
 * The service on the iPhone native, with a fake reader that has `steps` Steps records and a
 * server where each batch takes 21 seconds: past the iPhone limit, far inside Android's 8 minutes.
 */
async function iphoneSync(opts: { steps: number; background: boolean }) {
  hk.isHealthDataAvailableAsync.mockResolvedValue(true);
  hk.getRequestStatusForAuthorization.mockResolvedValue(2);
  const clock = { now: NOW };
  const app = { background: opts.background };
  const steps = Array.from({ length: opts.steps }, (_, i) => ({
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
  const ok = async (_p: string, init: { body: { samples: unknown[] } }) => {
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
  };
  const POST = jest.fn(ok);
  const storage = new HealthConnectStorage(memoryBackend());
  await storage.setEnabled(true);
  setHealthConnectDeps({
    native: { ...healthConnect, reader },
    storage,
    api: () => ({ POST }) as never,
    signedIn: async () => true,
    account: async () => '1',
    appVersion: '0.2.0',
    registerBackground: async () => undefined,
    backgroundEvery: async () => null,
    unregisterBackground: async () => undefined,
    runsInBackground: () => app.background,
    now: () => clock.now,
  });
  return { clock, POST, ok, app };
}
