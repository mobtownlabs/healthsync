import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Platform } from 'react-native';

import { ApiError } from '@/api/client';
import type { Connections } from '@/api/types';
import { memoryBackend } from '@/auth/tokenStore';
import type { SyncReport } from '@/health/engine';
import { setHealthConnectDeps, syncHealthConnect, type HealthConnectDeps } from '@/health/service';
import { HealthConnectStorage } from '@/health/storage';
import { describeProgress, describeReport, HealthConnectCard } from '@/screens/HealthConnectCard';

jest.mock('expo-router', () => ({ router: { push: jest.fn() } }));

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
async function setUp() {
  const storage = new HealthConnectStorage(memoryBackend());
  await storage.setEnabled(true);
  await storage.saveReport(FAILED);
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
  const grants = { types: ['Steps' as const], background: true, history: true };
  setHealthConnectDeps({
    native: {
      supported: true,
      platform: 'health_connect',
      name: 'Health Connect',
      availability: async () => 'available',
      initialize: async () => true,
      requestPermissions: async () => grants,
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
    },
    storage,
    api: () => ({ POST: post }) as never,
    signedIn: async () => true,
    appVersion: 'test',
    registerBackground: async () => undefined,
    backgroundEvery: async () => 180,
    unregisterBackground: async () => undefined,
    runsInBackground: (reason: string) => reason === 'background',
    now: Date.now,
  } as HealthConnectDeps);
  await render(<HealthConnectCard data={DATA} onChange={async () => undefined} />);
  return { answers, post };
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
