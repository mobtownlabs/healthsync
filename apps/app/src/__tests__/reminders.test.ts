import * as Notifications from 'expo-notifications';

import { createApiClient } from '@/api/client';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { STATUS, WEEKLY } from '@/notifications/__fixtures__/doseStatus';
import { MAX_SCHEDULED, remindersFor, syncReminders } from '@/notifications/reminders';

jest.mock('expo-notifications', () => ({
  getPermissionsAsync: jest.fn(),
  requestPermissionsAsync: jest.fn(),
  setNotificationChannelAsync: jest.fn(async () => null),
  getAllScheduledNotificationsAsync: jest.fn(),
  cancelScheduledNotificationAsync: jest.fn(async () => undefined),
  scheduleNotificationAsync: jest.fn(async () => 'id'),
  setNotificationHandler: jest.fn(),
  addNotificationResponseReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
  getLastNotificationResponse: jest.fn(() => null),
  clearLastNotificationResponse: jest.fn(),
  AndroidImportance: { HIGH: 6 },
  IosAuthorizationStatus: { PROVISIONAL: 3 },
  SchedulableTriggerInputTypes: { DATE: 'date' },
}));

const N = Notifications as jest.Mocked<typeof Notifications>;
const NOW = new Date('2026-12-10T17:00:00Z');

function api(body: unknown = STATUS) {
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  return createApiClient(
    'http://test.invalid',
    session,
    async () =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  jest.useFakeTimers({ now: NOW, doNotFake: ['setTimeout', 'setImmediate', 'queueMicrotask'] });
});

afterEach(() => jest.useRealTimers());

describe('remindersFor', () => {
  it('maps the plan to dated notifications, soonest first, with stable identifiers', () => {
    const out = remindersFor(STATUS, NOW);
    expect(out.map((r) => r.identifier)).toEqual([
      `dose-7-heads_up-${Date.parse('2026-12-13T01:00:00Z')}`,
      `dose-7-heads_up-${Date.parse('2026-12-13T12:00:00Z')}`,
      `dose-7-due-${Date.parse('2026-12-13T13:00:00Z')}`,
      `dose-7-overdue-${Date.parse('2026-12-13T17:00:00Z')}`,
    ]);
    expect(out[2]).toMatchObject({
      title: 'Dose reminder',
      body: 'Your dose is due.',
      data: { kind: 'dose', url: '/doses' },
    });
    expect(out[2]!.date.toISOString()).toBe('2026-12-13T13:00:00.000Z');
  });

  it('leaves out times already past, paused schedules, and keeps under the iOS limit', () => {
    expect(remindersFor(STATUS, new Date('2026-12-13T12:30:00Z'))).toHaveLength(2);
    expect(remindersFor({ ...STATUS, schedules: [{ ...WEEKLY, active: false }] }, NOW)).toEqual([]);
    const many = Array.from({ length: 30 }, (_, i) => ({ ...WEEKLY, id: i }));
    expect(remindersFor({ ...STATUS, schedules: many }, NOW)).toHaveLength(MAX_SCHEDULED);
  });
});

describe('syncReminders', () => {
  it('cancels only its own notifications and schedules the plan', async () => {
    N.getPermissionsAsync.mockResolvedValue({ granted: true, status: 'granted' } as never);
    N.getAllScheduledNotificationsAsync.mockResolvedValue([
      { identifier: 'dose-7-due-1' },
      { identifier: 'someone-else' },
    ] as never);

    const result = await syncReminders(api());

    expect(result).toEqual({ permission: 'granted', scheduled: 4 });
    expect(N.cancelScheduledNotificationAsync).toHaveBeenCalledTimes(1);
    expect(N.cancelScheduledNotificationAsync).toHaveBeenCalledWith('dose-7-due-1');
    expect(N.scheduleNotificationAsync).toHaveBeenCalledTimes(4);
    const first = N.scheduleNotificationAsync.mock.calls[0]![0];
    expect(first).toMatchObject({
      identifier: expect.stringMatching(/^dose-7-heads_up-/),
      content: { title: 'Dose reminder', body: 'Your dose is due in 12 hours.' },
      trigger: { type: 'date', channelId: 'dose-reminders' },
    });
    // The drug's name stays out of the text unless the schedule allows it.
    for (const [req] of N.scheduleNotificationAsync.mock.calls) {
      expect(JSON.stringify(req.content)).not.toContain('examplemed');
    }
  });

  it('does nothing without permission', async () => {
    N.getPermissionsAsync.mockResolvedValue({
      granted: false,
      status: 'undetermined',
      canAskAgain: true,
    } as never);
    expect(await syncReminders(api())).toEqual({ permission: 'undetermined', scheduled: 0 });
    expect(N.getAllScheduledNotificationsAsync).not.toHaveBeenCalled();
    expect(N.scheduleNotificationAsync).not.toHaveBeenCalled();
  });

  it('clears old reminders when no schedule is active', async () => {
    N.getPermissionsAsync.mockResolvedValue({ granted: true, status: 'granted' } as never);
    N.getAllScheduledNotificationsAsync.mockResolvedValue([
      { identifier: 'dose-1-due-5' },
    ] as never);
    const result = await syncReminders(api({ ...STATUS, schedules: [] }));
    expect(result.scheduled).toBe(0);
    expect(N.cancelScheduledNotificationAsync).toHaveBeenCalledWith('dose-1-due-5');
    expect(N.scheduleNotificationAsync).not.toHaveBeenCalled();
  });
});
