import appConfig from '../../app.config';
import easConfig from '../../eas.json';

import { ApiError } from '@/api/client';
import { memoryBackend } from '@/auth/tokenStore';
import { HC_MANIFEST_PERMISSIONS } from '@/health/catalog';
import type { HealthConnectReader } from '@/health/engine';
import type { HcGrants, HealthConnectNative } from '@/health/native.types';
import {
  accountFrom,
  BACKGROUND_RUN_MS,
  connectHealthConnect,
  disconnectHealthConnect,
  getLiveState,
  phoneHealth,
  PROGRESS_EVERY_MS,
  REQUEST_LIMIT_MS,
  setHealthConnectDeps,
  subscribeHealthConnect,
  syncHealthConnect,
  type HealthConnectDeps,
} from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';

// The plugin is plain JavaScript run by Expo at prebuild.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { addIncomingIntents } = require('../../plugins/with-incoming-intents');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { addOptionalCamera } = require('../../plugins/with-optional-camera');

const NOW = Date.UTC(2026, 11, 8, 12, 0);
const DAY = 86_400_000;

function setup(
  grants: HcGrants,
  opts: {
    signedIn?: boolean;
    platform?: 'apple_health' | 'health_connect';
    name?: 'Apple Health' | 'Health Connect';
  } = {},
) {
  const reader: HealthConnectReader = {
    readRecords: jest.fn(async () => ({ records: [] })),
    getChanges: jest.fn(async () => ({
      upserted: [],
      deleted: 0,
      nextToken: 'tok',
      expired: false,
      hasMore: false,
    })),
    workoutTotals: jest.fn(async () => ({})),
  };
  const native: HealthConnectNative = {
    supported: true,
    platform: opts.platform ?? 'health_connect',
    name: opts.name ?? 'Health Connect',
    availability: jest.fn(async () => 'available' as const),
    initialize: jest.fn(async () => true),
    requestPermissions: jest.fn(async () => grants),
    grants: jest.fn(async () => grants),
    openSettings: jest.fn(),
    reader,
  };
  const POST = jest.fn(async (_path: string, init: { body: { samples: unknown[] } }) => ({
    data: {
      platform: 'health_connect',
      received: init.body.samples.length,
      stored: 0,
      duplicates: 0,
      rejected: [],
      stored_by_type: {},
      glucose_readings_added: 0,
      blood_pressure_added: 0,
    },
    response: new Response('{}', { status: 200 }),
  }));
  const storage = new HealthConnectStorage(memoryBackend());
  const clock = { now: NOW };
  const pace: { minutes: number | null } = { minutes: null };
  /** Who is signed in: their account id, or null when no one is. */
  const who: { account: string | null } = { account: opts.signedIn === false ? null : '1' };
  const deps: HealthConnectDeps = {
    native,
    storage,
    api: () => ({ POST }) as never,
    signedIn: async () => who.account !== null,
    account: jest.fn(async () => who.account),
    appVersion: '0.2.0',
    registerBackground: jest.fn(async (minutes: number) => {
      pace.minutes = minutes;
    }),
    backgroundEvery: async () => pace.minutes,
    unregisterBackground: jest.fn(async () => undefined),
    runsInBackground: (reason) => reason === 'background',
    now: () => clock.now,
  };
  setHealthConnectDeps(deps);
  return { deps, native, storage, POST, clock, pace, reader, who };
}

afterEach(() => setHealthConnectDeps(null));

const ALL: HcGrants = { types: ['Steps', 'Weight'], background: true, history: null };

describe('Health Connect service', () => {
  it('connects, registers the background task and syncs with the platform and version', async () => {
    const { deps, storage, POST } = setup(ALL);
    const grants = await connectHealthConnect();
    expect(grants.types).toEqual(['Steps', 'Weight']);
    expect(await storage.isEnabled()).toBe(true);
    expect(deps.registerBackground).toHaveBeenCalled();

    const { report, skipped } = await syncHealthConnect('manual');
    expect(skipped).toBeNull();
    expect(report?.ok).toBe(true);
    expect(POST).toHaveBeenCalledWith(
      '/api/v1/ingest',
      expect.objectContaining({
        body: { platform: 'health_connect', app_version: '0.2.0', samples: [] },
      }),
    );
    expect((await storage.lastReport())?.finishedAt).toBe(NOW);
  });

  it('phoneHealth follows the native module', () => {
    setup(ALL, { platform: 'apple_health', name: 'Apple Health' });
    expect(phoneHealth()).toEqual({
      supported: true,
      platform: 'apple_health',
      name: 'Apple Health',
    });
  });

  it('an iPhone sync sends apple_health and reads 90 days back', async () => {
    const { storage, POST, reader } = setup(
      { types: ['Steps'], background: true, history: null },
      { platform: 'apple_health', name: 'Apple Health' },
    );
    await storage.setEnabled(true);
    await syncHealthConnect('manual');
    expect(POST).toHaveBeenCalledWith(
      '/api/v1/ingest',
      expect.objectContaining({ body: expect.objectContaining({ platform: 'apple_health' }) }),
    );
    expect((reader.readRecords as jest.Mock).mock.calls[0][1]).toBe(NOW - 90 * DAY);
  });

  it('names the platform in the unreadable-data error', async () => {
    const { storage, reader } = setup(
      { types: ['Steps'], background: true, history: null },
      { platform: 'apple_health', name: 'Apple Health' },
    );
    await storage.setEnabled(true);
    (reader.readRecords as jest.Mock).mockRejectedValue(new Error('denied'));
    const { report } = await syncHealthConnect('manual');
    expect(report?.error).toContain('Apple Health');
    expect(report?.error).not.toContain('Health Connect');
  });

  it("skips with the platform's name when it does not start", async () => {
    const { native, storage } = setup(ALL, { platform: 'apple_health', name: 'Apple Health' });
    await storage.setEnabled(true);
    (native.initialize as jest.Mock).mockResolvedValue(false);
    expect((await syncHealthConnect('manual')).skipped).toBe('Apple Health did not start.');
  });

  it('switches nothing on when nothing was allowed', async () => {
    const { storage } = setup({ types: [], background: false, history: false });
    await connectHealthConnect();
    expect(await storage.isEnabled()).toBe(false);
  });

  it('cuts off a request that never answers, and tries again', async () => {
    const { deps, storage, POST } = setup(ALL);
    await storage.setEnabled(true);
    const answer = POST.getMockImplementation()!;
    POST.mockImplementationOnce(
      (_path, init) =>
        new Promise((_resolve, reject) => {
          (init as unknown as { signal: AbortSignal }).signal.addEventListener('abort', () =>
            reject(new Error('Aborted')),
          );
        }),
    ).mockImplementation(answer);
    setHealthConnectDeps(deps);
    jest.useFakeTimers();
    try {
      const sync = syncHealthConnect('manual');
      await jest.advanceTimersByTimeAsync(REQUEST_LIMIT_MS + 2_000);
      expect((await sync).report?.ok).toBe(true);
      expect(POST).toHaveBeenCalledTimes(2);
    } finally {
      jest.useRealTimers();
    }
  });

  it('runs one sync at a time', async () => {
    const { storage, POST } = setup(ALL);
    await storage.setEnabled(true);
    const [a, b] = await Promise.all([syncHealthConnect('manual'), syncHealthConnect('manual')]);
    expect(a).toBe(b);
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it('skips when not connected, signed out, or in the background without permission', async () => {
    let s = setup(ALL);
    expect((await syncHealthConnect('manual')).skipped).toMatch(/not connected/);

    s = setup(ALL, { signedIn: false });
    await s.storage.setEnabled(true);
    expect((await syncHealthConnect('manual')).skipped).toMatch(/Sign in/);

    s = setup({ ...ALL, background: false });
    await s.storage.setEnabled(true);
    expect((await syncHealthConnect('background')).skipped).toMatch(/Background access/);
    expect((await syncHealthConnect('manual')).skipped).toBeNull();
    expect(s.POST).toHaveBeenCalledTimes(1);
  });

  it('syncs on app open at most every 15 minutes', async () => {
    const { storage, POST } = setup(ALL);
    await storage.setEnabled(true);
    await syncHealthConnect('open');
    expect((await syncHealthConnect('open')).skipped).toMatch(/few minutes/);
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it('disconnects: off, cursors forgotten, background task removed', async () => {
    const { deps, storage } = setup(ALL);
    await connectHealthConnect();
    await syncHealthConnect('manual');
    expect(await storage.get('Steps')).not.toBeNull();
    await disconnectHealthConnect();
    expect(await storage.isEnabled()).toBe(false);
    expect(await storage.get('Steps')).toBeNull();
    expect(deps.unregisterBackground).toHaveBeenCalled();
    expect((await syncHealthConnect('manual')).skipped).toMatch(/not connected/);
  });
});

describe("the phone's health data belongs to the account signed in", () => {
  const read = (reader: HealthConnectReader) => (reader.readRecords as jest.Mock).mock.calls.length;

  it('the same person keeps their place across signing out and in, with no second backfill', async () => {
    const { storage, POST, reader, who } = setup(ALL);
    await connectHealthConnect();
    await syncHealthConnect('connect');
    const backfill = read(reader);
    expect(backfill).toBeGreaterThan(0);
    const steps = await storage.get('Steps');

    who.account = null; // signed out
    expect((await syncHealthConnect('manual')).skipped).toBe('Sign in to sync.');
    expect(POST).toHaveBeenCalledTimes(1);
    expect(await storage.get('Steps')).toEqual(steps);

    who.account = '1';
    const { report } = await syncHealthConnect('manual');
    expect(report?.byType.Steps?.mode).toBe('changes');
    expect(read(reader)).toBe(backfill);
    expect(await storage.isEnabled()).toBe(true);
  });

  it('someone else who signs in starts over, and connecting reads their 90 days', async () => {
    const { storage, POST, reader, who } = setup(ALL);
    await connectHealthConnect();
    await syncHealthConnect('connect');
    expect(POST).toHaveBeenCalledTimes(1);

    who.account = '2';
    expect((await syncHealthConnect('open')).skipped).toBe('Health Connect is not connected.');
    expect(POST).toHaveBeenCalledTimes(1); // nothing of this phone went to the second account
    expect(await storage.isEnabled()).toBe(false);
    expect(await storage.get('Steps')).toBeNull();
    expect(await storage.get('Weight')).toBeNull();
    expect(await storage.lastReport()).toBeNull();

    (reader.readRecords as jest.Mock).mockClear();
    await connectHealthConnect();
    const { report } = await syncHealthConnect('connect');
    expect(report?.byType.Steps?.mode).toBe('backfill');
    expect((reader.readRecords as jest.Mock).mock.calls[0][1]).toBe(NOW - 90 * DAY);

    // And the first person, back on this phone, starts over too.
    who.account = '1';
    expect((await syncHealthConnect('manual')).skipped).toMatch(/not connected/);
    expect(await storage.get('Steps')).toBeNull();
  });

  it("connecting as someone else forgets the last person's place, Change permissions keeps one's own", async () => {
    const { storage, who } = setup(ALL);
    await connectHealthConnect();
    await syncHealthConnect('connect');
    const steps = await storage.get('Steps');
    await connectHealthConnect(); // Change permissions
    expect(await storage.get('Steps')).toEqual(steps);

    who.account = '2';
    await connectHealthConnect();
    expect(await storage.get('Steps')).toBeNull();
    expect(await storage.isEnabled()).toBe(true);
  });

  it('sends nothing when it cannot tell who is signed in', async () => {
    const { deps, storage, POST } = setup(ALL);
    await connectHealthConnect();
    (deps.account as jest.Mock).mockRejectedValueOnce(new ApiError('Offline', 0, 'offline'));
    expect((await syncHealthConnect('manual')).skipped).toBe(
      'Could not check which account is signed in. The next sync tries again.',
    );
    expect(POST).not.toHaveBeenCalled();
    expect(await storage.isEnabled()).toBe(true);
  });

  it('a phone that synced before accounts were recorded keeps its place for the person signed in', async () => {
    const { storage, reader, who } = setup(ALL);
    await storage.setEnabled(true);
    await storage.set('Steps', { token: 'tok', syncedAt: NOW - DAY });
    await storage.set('Weight', { token: 'tok', syncedAt: NOW - DAY });
    const { report } = await syncHealthConnect('manual');
    expect(report?.byType.Steps?.mode).toBe('changes');
    expect(read(reader)).toBe(0);

    who.account = '2';
    expect((await syncHealthConnect('manual')).skipped).toMatch(/not connected/);
    expect(await storage.get('Steps')).toBeNull();
  });

  it('asks the server who is signed in once per access token', async () => {
    let token: string | null = 'a1';
    const me = jest.fn(async () => ({ id: 7 }));
    const account = accountFrom(async () => token, me);
    expect(await account()).toBe('7');
    expect(await account()).toBe('7');
    expect(me).toHaveBeenCalledTimes(1);
    token = 'a2'; // refreshed, or someone else signed in
    me.mockResolvedValueOnce({ id: 8 });
    expect(await account()).toBe('8');
    expect(me).toHaveBeenCalledTimes(2);
    token = null;
    expect(await account()).toBeNull();
    expect(me).toHaveBeenCalledTimes(2);
  });
});

describe('a sync that is not finished', () => {
  const steps = (n: number) =>
    Array.from({ length: n }, (_, i) => ({
      startTime: new Date(NOW - (i + 1) * 60_000).toISOString(),
      endTime: new Date(NOW - i * 60_000).toISOString(),
      count: 5,
      metadata: { id: `s${i}` },
    }));
  const refused = async () => {
    throw new ApiError('Sign in again.', 401, 'http_401');
  };
  async function ready(grants = ALL) {
    const s = setup(grants);
    await s.storage.setEnabled(true);
    (s.reader.readRecords as jest.Mock).mockImplementation(async (type: string) => ({
      records: type === 'Steps' ? steps(2500) : [],
    }));
    return s;
  }

  it('runs the background task more often until it is done, then as usual', async () => {
    const { deps, POST, pace } = await ready();
    const answer = POST.getMockImplementation()!;
    POST.mockImplementationOnce(answer).mockImplementationOnce(refused);
    await syncHealthConnect('manual');
    expect(pace.minutes).toBe(15);
    await syncHealthConnect('manual');
    expect(pace.minutes).toBe(180);
    expect(deps.registerBackground).toHaveBeenLastCalledWith(180);
  });

  it('does not when background access is not allowed', async () => {
    const { deps, POST } = await ready({ ...ALL, background: false });
    POST.mockImplementationOnce(refused);
    await syncHealthConnect('manual');
    expect(deps.registerBackground).not.toHaveBeenCalled();
  });

  it('does not for a type that cannot be read', async () => {
    const { reader, pace } = await ready();
    (reader.readRecords as jest.Mock).mockRejectedValue(new Error('SecurityException'));
    await syncHealthConnect('manual');
    expect(pace.minutes).toBe(180);
  });

  it('carries on at once when the app opens, even minutes after a good sync', async () => {
    const { storage, native } = await ready({ ...ALL, types: ['Weight'] });
    await syncHealthConnect('open');
    expect((await syncHealthConnect('open')).skipped).toMatch(/few minutes/);
    (native.grants as jest.Mock).mockResolvedValue(ALL); // Steps allowed too
    const { report } = await syncHealthConnect('open');
    expect(report).toMatchObject({ ok: true, sent: 2500 });
    expect(await storage.unfinished(ALL.types)).toEqual([]);
  });

  it('in the background stops before Android would, and goes on in the next run', async () => {
    const { storage, POST, clock, pace, deps } = await ready();
    pace.minutes = 15;
    const answer = POST.getMockImplementation()!;
    POST.mockImplementation(async (path, init) => {
      clock.now += BACKGROUND_RUN_MS / 2 + 1;
      return answer(path, init);
    });
    const first = (await syncHealthConnect('background')).report;
    expect(first).toMatchObject({ ok: true, more: true, batches: 2 });
    expect(await storage.unfinished(ALL.types)).toEqual(['Steps', 'Weight']);
    POST.mockImplementation(answer);
    expect((await syncHealthConnect('background')).report).toMatchObject({ ok: true });
    expect(await storage.unfinished(ALL.types)).toEqual([]);

    // Nothing left, so the frequent runs do nothing until 3 hours have passed.
    POST.mockClear();
    clock.now += 15 * 60_000;
    expect((await syncHealthConnect('background')).skipped).toMatch(/3 hours/);
    expect(POST).not.toHaveBeenCalled();
    clock.now += 3 * 60 * 60_000;
    expect((await syncHealthConnect('background')).report?.ok).toBe(true);
    // A new interval would cancel the task that is running.
    expect(deps.registerBackground).not.toHaveBeenCalled();
  });

  it('in the background does not wait to try again, because timers do not run there', async () => {
    const { POST } = await ready();
    POST.mockRejectedValue(new ApiError('Offline', 0, 'offline') as never);
    expect((await syncHealthConnect('background')).report?.ok).toBe(false);
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it('coming back to the app ends the pause before the next try', async () => {
    const { POST } = await ready();
    const answer = POST.getMockImplementation()!;
    POST.mockImplementation(async () => {
      throw new ApiError('Offline', 0, 'offline');
    });
    jest.useFakeTimers();
    try {
      const sync = syncHealthConnect('manual');
      await jest.advanceTimersByTimeAsync(1_000 + 3_000 + 10_000);
      expect(POST).toHaveBeenCalledTimes(4); // now in the 30 second pause
      POST.mockImplementation(answer);
      expect(syncHealthConnect('open')).toBe(sync);
      await jest.advanceTimersByTimeAsync(1);
      expect((await sync).report).toMatchObject({ ok: true, sent: 2500 });
    } finally {
      jest.useRealTimers();
    }
  });

  it('tells the screen about each type, and the count at most once a second', async () => {
    const { clock, POST } = await ready();
    const answer = POST.getMockImplementation()!;
    const tick = { ms: 10 };
    POST.mockImplementation(async (path, init) => {
      clock.now += tick.ms;
      return answer(path, init);
    });
    const run = async () => {
      const seen: string[] = [];
      const stop = subscribeHealthConnect(() => {
        const { sending, sent } = getLiveState();
        const now = `${sending} ${sent}`;
        if (sending && seen.at(-1) !== now) seen.push(now);
      });
      await syncHealthConnect('manual');
      stop();
      return seen;
    };
    expect(await run()).toEqual(['Steps 0']);
    await disconnectHealthConnect();
    await connectHealthConnect();
    tick.ms = PROGRESS_EVERY_MS;
    expect(await run()).toEqual(['Steps 0', 'Steps 1000', 'Steps 2000', 'Steps 2500']);
  });
});

describe('with-incoming-intents plugin', () => {
  const MAIN = `package ai.example
class MainActivity : ReactActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(null)
  }
}
`;

  it('routes shared files and Health Connect privacy links, once', () => {
    const out: string = addIncomingIntents(MAIN);
    expect(out).toContain('viewIncomingIntent(intent)\n    super.onCreate(null)');
    expect(out).toContain('androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE');
    expect(out).toContain('android.intent.action.VIEW_PERMISSION_USAGE');
    expect(out).toContain('healthsync://health-connect/privacy');
    expect(out).toContain('EXTRA_STREAM');
    expect(addIncomingIntents(out)).toBe(out);
  });
});

describe('app.config.ts', () => {
  it('declares exactly the Health Connect read permissions in the catalog', () => {
    const config = appConfig({ config: {} } as never);
    expect(config.version).toBe('0.10.0');
    // R8 strips a constructor WorkManager needs at startup (see app.config.ts).
    expect(config.plugins).toContainEqual([
      'expo-build-properties',
      { android: expect.objectContaining({ enableMinifyInReleaseBuilds: false }) },
    ]);
    const declared = [...(config.android?.permissions ?? [])].sort();
    expect(declared).toEqual([...HC_MANIFEST_PERMISSIONS].sort());
    expect(declared.every((p) => p.includes('.READ_'))).toBe(true);
  });

  it('asks for the camera in plain words, and never for the microphone', () => {
    const { plugins = [] } = appConfig({ config: {} } as never);
    const picker = plugins.find((p) => Array.isArray(p) && p[0] === 'expo-image-picker');
    expect(picker).toEqual([
      'expo-image-picker',
      {
        cameraPermission: expect.stringMatching(/photo of a meal/),
        photosPermission: expect.stringMatching(/photo of a meal/),
        microphonePermission: false,
      },
    ]);
  });

  it('reads Apple Health, never writes, with background delivery', () => {
    const { plugins = [] } = appConfig({ config: {} } as never);
    const hk = plugins.find(
      (p) => Array.isArray(p) && p[0] === '@kingstinct/react-native-healthkit',
    );
    expect(hk).toBeDefined();
    const opts = (hk as [string, Record<string, unknown>])[1];
    // App Store Connect refuses a HealthKit build without this string (ITMS-90683), even read only.
    expect(String(opts.NSHealthUpdateUsageDescription)).toMatch(/never writes/);
    expect(String(opts.NSHealthUpdateUsageDescription)).not.toMatch(/:| -- /);
    expect(opts.background).toBe(true);
    expect(String(opts.NSHealthShareUsageDescription)).toMatch(/^healthsync reads/);
    expect(String(opts.NSHealthShareUsageDescription)).not.toMatch(/:| -- /);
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

  it('does not require a camera', () => {
    const manifest = addOptionalCamera({});
    const camera = { 'android:name': 'android.hardware.camera', 'android:required': 'false' };
    expect(manifest['uses-feature']).toEqual([{ $: camera }]);
    expect(addOptionalCamera(manifest)['uses-feature']).toHaveLength(1);
  });

  describe('plain http', () => {
    const FLAG = 'HEALTHSYNC_ALLOW_HTTP_FOR_TESTS';
    const build = () => JSON.stringify(appConfig({ config: {} } as never));
    afterEach(() => {
      delete process.env[FLAG];
      delete process.env.EAS_BUILD;
    });

    it('is refused by a normal build, which never mentions it', () => {
      expect(build()).not.toMatch(/cleartext/i);
    });

    it('is allowed only for the Android test on an emulator', () => {
      process.env[FLAG] = '1';
      expect(build()).toContain('"usesCleartextTraffic":true');
    });

    it('can never be allowed in an EAS build, and eas.json does not ask for it', () => {
      process.env[FLAG] = '1';
      process.env.EAS_BUILD = 'true';
      expect(build).toThrow('never in an EAS build');
      expect(JSON.stringify(easConfig)).not.toContain(FLAG);
    });
  });
});
