import appConfig from '../../app.config';
import easConfig from '../../eas.json';

import { memoryBackend } from '@/auth/tokenStore';
import { HC_MANIFEST_PERMISSIONS } from '@/health/catalog';
import type { HealthConnectReader } from '@/health/engine';
import type { HcGrants, HealthConnectNative } from '@/health/native.types';
import {
  connectHealthConnect,
  disconnectHealthConnect,
  REQUEST_LIMIT_MS,
  setHealthConnectDeps,
  syncHealthConnect,
  type HealthConnectDeps,
} from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';

// The plugin is plain JavaScript run by Expo at prebuild.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { addIncomingIntents } = require('../../plugins/with-incoming-intents');

const NOW = Date.UTC(2026, 11, 8, 12, 0);

function setup(grants: HcGrants, opts: { signedIn?: boolean } = {}) {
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
  const deps: HealthConnectDeps = {
    native,
    storage,
    api: () => ({ POST }) as never,
    signedIn: async () => opts.signedIn ?? true,
    appVersion: '0.2.0',
    registerBackground: jest.fn(async () => undefined),
    unregisterBackground: jest.fn(async () => undefined),
    now: () => NOW,
  };
  setHealthConnectDeps(deps);
  return { deps, native, storage, POST };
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
    expect(config.version).toBe('0.2.3');
    // R8 strips a constructor WorkManager needs at startup (see app.config.ts).
    expect(config.plugins).toContainEqual([
      'expo-build-properties',
      { android: expect.objectContaining({ enableMinifyInReleaseBuilds: false }) },
    ]);
    const declared = [...(config.android?.permissions ?? [])].sort();
    expect(declared).toEqual([...HC_MANIFEST_PERMISSIONS].sort());
    expect(declared.every((p) => p.includes('.READ_'))).toBe(true);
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
