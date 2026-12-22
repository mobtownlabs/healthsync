import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Platform } from 'react-native';

import { ApiError } from '@/api/client';
import type { Connections } from '@/api/types';
import { memoryBackend } from '@/auth/tokenStore';
import type { SyncReport } from '@/health/engine';
import * as HealthKit from '@kingstinct/react-native-healthkit';

import { HC_DATA_TYPES } from '@/health/catalog';
import { healthConnect as appleHealth } from '@/health/native.ios';
import type { HealthConnectNative } from '@/health/native.types';
import { setHealthConnectDeps, syncHealthConnect, type HealthConnectDeps } from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';
import { confirmAction } from '@/lib/confirm';
import { describeProgress, describeReport, HealthConnectCard } from '@/screens/HealthConnectCard';

jest.mock('expo-router', () => ({ router: { push: jest.fn() } }));
jest.mock('@/lib/confirm', () => ({ confirmAction: jest.fn(async () => true) }));

const OLD_ERROR = 'The connection dropped partway.';
const FAILED: SyncReport = {
  startedAt: 1,
  finishedAt: Date.UTC(2026, 11, 8, 12, 0),
  ok: false,
  error: OLD_ERROR,
  batches: 78,
  sent: 78000,
  stored: 77946,
  duplicates: 0,
  rejected: 0,
  byType: {},
};
const DATA = { health: {}, status: {} } as unknown as Connections;

/** A phone with 3 step records to send, and a server that answers when the test says so. */
async function setUp(
  opts: {
    iphone?: boolean;
    enabled?: boolean;
    data?: Connections;
    askFails?: Error;
    /** Use the real iPhone module over the library mock, keeping only the fake reader. */
    realIphone?: boolean;
  } = {},
) {
  const { iphone = false, enabled = true, data = DATA, askFails, realIphone = false } = opts;
  const storage = new HealthConnectStorage(memoryBackend());
  if (enabled) {
    await storage.setEnabled(true);
    await storage.saveReport(FAILED);
  }
  const answers: { ok: () => void; fail: (e: Error) => void }[] = [];
  const post = jest.fn(
    (_path: string, init: { body: { samples: unknown[] } }) =>
      new Promise((resolve, reject) => {
        const n = init.body.samples.length;
        answers.push({
          ok: () =>
            resolve({
              data: { received: n, stored: n, duplicates: 0, rejected: [] },
              response: { ok: true, status: 200 },
            }),
          fail: reject,
        });
      }),
  );
  const grants = iphone
    ? {
        types: HC_DATA_TYPES.map((t) => t.recordType),
        background: true,
        history: null,
      }
    : { types: ['Steps' as const], background: true, history: true };
  const requestPermissions = jest.fn(async () => {
    if (askFails) throw askFails;
    return grants;
  });
  const fake: HealthConnectNative = {
    supported: true,
    platform: iphone ? 'apple_health' : 'health_connect',
    name: iphone ? 'Apple Health' : 'Health Connect',
    availability: async () => 'available',
    initialize: async () => true,
    requestPermissions,
    grants: async () => grants,
    openSettings: () => undefined,
    reader: {
      readRecords: async () => ({
        records: [1, 2, 3].map((i) => ({
          startTime: `2026-12-07T0${i}:00:00Z`,
          endTime: `2026-12-07T0${i}:10:00Z`,
          startZoneOffset: { totalSeconds: 0 },
          count: 100,
          metadata: { id: `s${i}`, dataOrigin: 'com.example.tracker' },
        })),
      }),
      getChanges: async () => ({
        upserted: [],
        deleted: 0,
        nextToken: 't',
        expired: false,
        hasMore: false,
      }),
      workoutTotals: async () => ({}),
    },
  };
  setHealthConnectDeps({
    native: realIphone ? { ...appleHealth, reader: fake.reader } : fake,
    storage,
    api: () => ({ POST: post }) as never,
    signedIn: async () => true,
    account: async () => '1',
    appVersion: 'test',
    registerBackground: async () => undefined,
    backgroundEvery: async () => 180,
    unregisterBackground: async () => undefined,
    runsInBackground: (reason: string) => reason === 'background',
    now: Date.now,
  } as HealthConnectDeps);
  await render(<HealthConnectCard data={data} onChange={async () => undefined} />);
  return { answers, post, requestPermissions };
}

const os = Platform.OS;
beforeEach(() => {
  Platform.OS = 'android';
});
afterEach(() => {
  Platform.OS = os;
  setHealthConnectDeps(null);
});

it('offers Sync now after a failed sync', async () => {
  await setUp();
  expect(await screen.findByText(OLD_ERROR)).toBeTruthy();
  expect(screen.getByText('Sync now')).toBeTruthy();
});

it('while syncing, says so, and takes the last error away', async () => {
  const { answers } = await setUp();
  await screen.findByText(OLD_ERROR);
  let sync!: Promise<unknown>;
  await act(async () => {
    sync = syncHealthConnect('open'); // the app starts this by itself when it opens
  });
  expect(await screen.findByText('Syncing')).toBeTruthy();
  expect(screen.queryByText(OLD_ERROR)).toBeNull();
  expect(screen.getByText(/Keep the app open/)).toBeTruthy();

  await waitFor(() => expect(answers).toHaveLength(1));
  expect(await screen.findByText(/^Sending steps\. Keep the app open/)).toBeTruthy();
  await act(async () => {
    answers[0]!.ok();
    await sync;
  });
  expect(await screen.findByText('Sync now')).toBeTruthy();
  expect(screen.queryByText(OLD_ERROR)).toBeNull();
  expect(screen.getByText(/3 new/)).toBeTruthy();
});

it('after a refused sync, shows the new error once, with Sync now', async () => {
  const { answers } = await setUp();
  await fireEvent.press(await screen.findByText('Sync now'));
  await waitFor(() => expect(answers).toHaveLength(1));
  await act(async () => {
    answers[0]!.fail(new ApiError('Sign in again.', 401, 'http_401'));
  });
  expect(await screen.findByText('Sync now')).toBeTruthy();
  expect(screen.getAllByText('Sign in again.')).toHaveLength(1);
});

it('on Android, shows what Health Connect said when asking fails', async () => {
  await setUp({ enabled: false, askFails: new Error('Health Connect is not responding.') });
  await fireEvent.press(await screen.findByText('Connect Health Connect'));
  await fireEvent.press(screen.getByText('Continue'));
  expect(await screen.findByText('Health Connect is not responding.')).toBeTruthy();
});

it('says what is happening in plain words', () => {
  expect(describeProgress(0, null)).toMatch(/^Looking for new data\. Keep the app open/);
  expect(describeProgress(12000, 'HeartRate')).toMatch(
    /^Sending heart rate\. 12,000 records sent so far\. Keep the app open/,
  );
  expect(describeProgress(1, 'Vo2Max')).toMatch(/^Sending VO2 max\./);
  expect(describeReport({ ...FAILED, ok: true, error: undefined, more: true })).toMatch(
    /There is more to send, and the next sync carries on\.$/,
  );
});

it('on Android, says nothing was allowed when no type was', async () => {
  const { requestPermissions, post } = await setUp({ enabled: false });
  requestPermissions.mockResolvedValueOnce({ types: [], background: false, history: false });
  await fireEvent.press(await screen.findByText('Connect Health Connect'));
  await fireEvent.press(screen.getByText('Continue'));
  expect(
    await screen.findByText('Nothing was allowed, so healthsync is not reading Health Connect.'),
  ).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

describe('on an iPhone', () => {
  beforeEach(() => {
    Platform.OS = 'ios';
  });

  it('the iPhone card names no allowed types and says where to change access', async () => {
    await setUp({ iphone: true });
    expect(await screen.findByText('Apple Health')).toBeTruthy();
    expect(
      screen.getByText(
        'Apple Health does not tell apps what you allowed. To change it, open Settings, then Health, then Data Access and Devices, then healthsync.',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Syncs when you open the app, and in the background when Apple Health has new data. iOS decides how often.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/Allowed to read/)).toBeNull();
    expect(screen.queryByText(/Not allowed to read/)).toBeNull();
    expect(screen.queryByText(/Health Connect/)).toBeNull();
    expect(screen.queryByText('Change permissions')).toBeNull();
  });

  it('connects Apple Health after the explanation', async () => {
    const { requestPermissions, post } = await setUp({ iphone: true, enabled: false });
    await fireEvent.press(await screen.findByText('Connect Apple Health'));
    expect(
      screen.getByText(/^Apple Health will ask which types healthsync may read\./),
    ).toBeTruthy();
    expect(screen.getByText(/starting with the last 90 days, and after that only/)).toBeTruthy();
    await fireEvent.press(screen.getByText('Continue'));
    expect(
      await screen.findByText(
        'Connected. The first sync reads the last 90 days, which can take several minutes.',
      ),
    ).toBeTruthy();
    expect(requestPermissions).toHaveBeenCalled();
    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0]![1].body).toMatchObject({ platform: 'apple_health' });
  });

  it('when the sheet connects nothing, says how to try again', async () => {
    // HealthKit says the request did not go through, and the status still says to ask.
    const hk = jest.mocked(HealthKit);
    hk.isHealthDataAvailableAsync.mockResolvedValue(true);
    hk.requestAuthorization.mockResolvedValueOnce(false);
    try {
      const { post } = await setUp({ iphone: true, enabled: false, realIphone: true });
      await fireEvent.press(await screen.findByText('Connect Apple Health'));
      await fireEvent.press(screen.getByText('Continue'));
      expect(
        await screen.findByText(
          'Apple Health was not connected. Tap Connect Apple Health to try again.',
        ),
      ).toBeTruthy();
      expect(screen.getByText('Connect Apple Health')).toBeTruthy();
      expect(post).not.toHaveBeenCalled();
    } finally {
      hk.isHealthDataAvailableAsync.mockResolvedValue(false);
      hk.requestAuthorization.mockClear();
    }
  });

  it("connects and syncs once Apple's sheet closes, though its status still says to ask", async () => {
    // As on the simulator in CI: Turn On All and Allow, the request resolves, and the status
    // HealthKit reports right after is shouldRequest (1, the global mock's default).
    const hk = jest.mocked(HealthKit);
    hk.isHealthDataAvailableAsync.mockResolvedValue(true);
    try {
      const { post } = await setUp({ iphone: true, enabled: false, realIphone: true });
      await fireEvent.press(await screen.findByText('Connect Apple Health'));
      await fireEvent.press(screen.getByText('Continue'));
      expect(
        await screen.findByText(
          'Connected. The first sync reads the last 90 days, which can take several minutes.',
        ),
      ).toBeTruthy();
      expect(hk.requestAuthorization).toHaveBeenCalledTimes(1);
      expect(screen.queryByText(/was not connected/)).toBeNull();
      await waitFor(() => expect(post).toHaveBeenCalled());
      expect(post.mock.calls[0]![1].body).toMatchObject({ platform: 'apple_health' });
    } finally {
      hk.isHealthDataAvailableAsync.mockResolvedValue(false);
    }
  });

  it('when Apple Health does not finish asking, says so plainly and offers Continue again', async () => {
    const raw =
      'Error Domain=com.apple.healthkit Code=100 "Authorization session timed out" UserInfo={NSLocalizedDescription=Authorization session timed out}';
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
    const { requestPermissions } = await setUp({
      iphone: true,
      enabled: false,
      askFails: new Error(raw),
    });
    await fireEvent.press(await screen.findByText('Connect Apple Health'));
    await fireEvent.press(screen.getByText('Continue'));
    expect(
      await screen.findByText(
        'Apple Health did not finish asking which types healthsync may read. Tap Continue to try again. If it keeps happening, open Settings, then Health, then Data Access and Devices, then healthsync.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/com\.apple\.healthkit|timed out|Code=/)).toBeNull();
    expect(warn).toHaveBeenCalledWith('Apple Health did not finish asking.', expect.any(Error));
    expect(screen.getByText('Continue')).toBeTruthy();
    expect(requestPermissions).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });

  it('disconnect asks about Apple Health and points to Settings', async () => {
    await setUp({ iphone: true });
    await fireEvent.press(await screen.findByText('Disconnect'));
    expect(confirmAction).toHaveBeenCalledWith(
      'Disconnect Apple Health?',
      'healthsync stops reading Apple Health on this iPhone. Data already sent stays on your server.',
      'Disconnect',
    );
    expect(
      await screen.findByText(
        'Disconnected. healthsync no longer reads Apple Health. To take back its access too, open Settings, then Health, then Data Access and Devices, then healthsync.',
      ),
    ).toBeTruthy();
  });

  it("shows an Android phone's data on an iPhone as information only", async () => {
    const data = {
      health: { health_connect: { level: 'ok', label: 'Connected' } },
      status: { health_connect: { last_success: '2026-12-08T12:00:00+00:00' } },
    } as unknown as Connections;
    await setUp({ iphone: true, enabled: false, data });
    expect(
      await screen.findByText(/Sent by the healthsync app on an Android phone\. Health Connect is/),
    ).toBeTruthy();
    expect(screen.getAllByText('Connect Apple Health')).toHaveLength(1);
    expect(screen.queryByText('Connect Health Connect')).toBeNull();
  });
});

it("shows an iPhone's data on Android as information only", async () => {
  const data = {
    health: { apple_health: { level: 'ok', label: 'Connected' } },
    status: {},
  } as unknown as Connections;
  await setUp({ data });
  expect(
    await screen.findByText(
      /^Sent by the healthsync app on an iPhone\. Apple Health is not on this/,
    ),
  ).toBeTruthy();
});
