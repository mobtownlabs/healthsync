import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as Notifications from 'expo-notifications';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { STATUS, SUGGESTION, WEEKLY } from '@/notifications/__fixtures__/doseStatus';
import DosesScreen from '@/screens/DosesScreen';

jest.mock('expo-notifications', () => ({
  getPermissionsAsync: jest.fn(async () => ({
    granted: false,
    status: 'undetermined',
    canAskAgain: true,
  })),
  requestPermissionsAsync: jest.fn(async () => ({ granted: true, status: 'granted' })),
  setNotificationChannelAsync: jest.fn(async () => null),
  getAllScheduledNotificationsAsync: jest.fn(async () => []),
  cancelScheduledNotificationAsync: jest.fn(async () => undefined),
  scheduleNotificationAsync: jest.fn(async () => 'id'),
  AndroidImportance: { HIGH: 6 },
  IosAuthorizationStatus: { PROVISIONAL: 3 },
  SchedulableTriggerInputTypes: { DATE: 'date' },
}));

// The phone is abroad. New doses say so, and the server turns the time into the profile's clock.
jest.mock('@/lib/phoneZone', () => ({ phoneTimeZone: () => 'Asia/Tokyo' }));

type Call = { method: string; path: string; body: unknown };

async function renderDoses(status = STATUS) {
  const calls: Call[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    const body = req.method === 'GET' ? null : await req.clone().json();
    calls.push({ method: req.method, path, body });
    const reply = (payload: unknown, code = 200) =>
      new Response(JSON.stringify(payload), {
        status: code,
        headers: { 'Content-Type': 'application/json' },
      });
    if (path === '/api/v1/doses/status') return reply(status);
    if (path === '/api/v1/schedules/suggestions') return reply([SUGGESTION]);
    if (path === '/api/v1/schedules' && req.method === 'GET')
      return reply(status.schedules.map(({ reminders: _r, ...s }) => s));
    if (path === '/api/v1/schedules' && req.method === 'POST')
      return reply({ ...WEEKLY, id: 9 }, 201);
    if (path === '/api/v1/doses' && req.method === 'POST')
      return reply({
        logged: true,
        duplicate: false,
        drug: 'examplemed',
        ts: '2026-12-10T12:00',
        dose_mg: 2.5,
        message: 'Logged examplemed at Dec 10 12:00.',
      });
    if (path === '/api/v1/doses') return reply([]);
    if (path === '/api/v1/me') return reply({ name: 'Sam Example', medication_list: [] });
    return reply({});
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <DosesScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  return calls;
}

describe('DosesScreen', () => {
  // The made-up reminders are in December 2026, and past ones are never scheduled, so the clock
  // is fixed before them. Only Date is faked; timers stay real.
  beforeAll(() => {
    jest.useFakeTimers({
      now: new Date(STATUS.now),
      doNotFake: [
        'hrtime',
        'nextTick',
        'performance',
        'queueMicrotask',
        'requestAnimationFrame',
        'cancelAnimationFrame',
        'requestIdleCallback',
        'cancelIdleCallback',
        'setImmediate',
        'clearImmediate',
        'setInterval',
        'clearInterval',
        'setTimeout',
        'clearTimeout',
      ],
    });
  });
  afterAll(() => {
    jest.useRealTimers();
  });

  it('shows a countdown card per schedule with its state in words', async () => {
    await renderDoses();
    expect(await screen.findByText('Next dose in 2 days 20 hours, Sunday 8:00 am')).toBeTruthy();
    expect(screen.getByText('Last dose 3 days 4 hours ago')).toBeTruthy();
    expect(screen.getByText('On track')).toBeTruthy();
    expect(screen.getByText('Every Sunday at 8:00 am')).toBeTruthy();
    expect(screen.getByTestId('dose-ring', { includeHiddenElements: true })).toBeTruthy();
    // Reminders are explained before the phone asks.
    expect(await screen.findByText('Turn on reminders')).toBeTruthy();
    expect(screen.getByText('Logged doses')).toBeTruthy();
  });

  it('logs a dose now from the card', async () => {
    const calls = await renderDoses();
    await fireEvent.press(await screen.findByText('Log dose now'));
    expect(await screen.findByText('Logged examplemed at Dec 10 12:00.')).toBeTruthy();
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/doses');
    expect(post?.body).toMatchObject({
      drug: 'examplemed',
      dose_mg: 2.5,
      timezone: 'Asia/Tokyo',
    });
  });

  it('sends the phone zone with a dose from the form', async () => {
    const calls = await renderDoses();
    await fireEvent.changeText(await screen.findByLabelText('Medication'), 'examplemed');
    await fireEvent.press(screen.getByText('Log dose'));
    expect(await screen.findByText('Logged examplemed at Dec 10 12:00.')).toBeTruthy();
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/doses');
    expect(post?.body).toMatchObject({ drug: 'examplemed', timezone: 'Asia/Tokyo' });
  });

  it('asks for permission only after the explanation, then schedules reminders', async () => {
    await renderDoses();
    const turnOn = await screen.findByText('Turn on reminders');
    jest
      .mocked(Notifications.getPermissionsAsync)
      .mockResolvedValue({ granted: true, status: 'granted' } as never);
    await fireEvent.press(turnOn);
    await waitFor(() => expect(Notifications.scheduleNotificationAsync).toHaveBeenCalled());
    expect(Notifications.requestPermissionsAsync).toHaveBeenCalledTimes(1);
  });

  it('adds a schedule from the suggestion', async () => {
    const calls = await renderDoses({ ...STATUS, schedules: [] });
    await fireEvent.press(await screen.findByText('Add a schedule'));
    expect(screen.getByText(/Suggested from your last 5 doses of othermed/)).toBeTruthy();
    await fireEvent.press(screen.getByText('Use suggested schedule'));
    await fireEvent.press(screen.getByText('Add schedule'));
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'POST' && c.path === '/api/v1/schedules')).toBeTruthy(),
    );
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/schedules');
    expect(post?.body).toMatchObject({
      drug: 'othermed',
      pattern: 'every_n_days',
      every_n_days: 3,
      weekday: null,
      time_of_day: '21:00',
      dose_mg: 10,
      remind_before: [60],
      overdue_after_hours: 4,
      show_name: false,
    });
    expect(await screen.findByText('Saved the schedule for othermed.')).toBeTruthy();
  });

  it('checks the form before saving', async () => {
    await renderDoses({ ...STATUS, schedules: [] });
    await fireEvent.press(await screen.findByText('Add a schedule'));
    await fireEvent.press(screen.getByText('Add schedule'));
    expect(await screen.findByText('Enter the medication name.')).toBeTruthy();
    await fireEvent.changeText(screen.getAllByLabelText('Medication')[0]!, 'examplemed');
    await fireEvent.changeText(screen.getByLabelText('Time'), '25:00');
    await fireEvent.press(screen.getByText('Add schedule'));
    expect(await screen.findByText(/Enter the time as hours and minutes/)).toBeTruthy();
  });
});
