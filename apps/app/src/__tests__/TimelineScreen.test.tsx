import { act, fireEvent, render, screen, within } from '@testing-library/react-native';
import { Dimensions } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { createGestureController } from 'react-native-gesture-handler/jest-utils';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import type { Timeline } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { chartTextSize } from '@/charts/palette';
import TimelineScreen from '@/screens/TimelineScreen';
import { chartFrame } from '@/timeline/TimeChart';

let mockParams: { card?: string; window?: string; now?: string } = {};
/** The screen's latest focus effect and its cleanup, to play leaving and coming back. */
const mockFocus: { effect?: () => void | (() => void); cleanup?: void | (() => void) } = {};

jest.mock('expo-router', () => {
  const { Text } = jest.requireActual('react-native');
  const { useEffect } = jest.requireActual('react');
  return {
    Link: ({ children }: { children: React.ReactNode }) => <Text>{children}</Text>,
    router: { navigate: jest.fn(), push: jest.fn() },
    useLocalSearchParams: () => mockParams,
    useFocusEffect: (effect: () => void | (() => void)) => {
      useEffect(() => {
        mockFocus.effect = effect;
        mockFocus.cleanup = effect();
        return () => {
          if (typeof mockFocus.cleanup === 'function') mockFocus.cleanup();
        };
      }, [effect]);
    },
  };
});

/** Leave the screen (another tab) and come back to it. */
const refocus = () =>
  act(() => {
    if (typeof mockFocus.cleanup === 'function') mockFocus.cleanup();
    mockFocus.cleanup = mockFocus.effect?.();
  });

/** 2026-12-21 at 1:40 pm, local wall time read as UTC (as the app does). */
const NOW = Date.UTC(2026, 11, 21, 13, 40);
const MIN = 6e4;
const HOUR = 36e5;
const WIDTH = 360;

const iso = (ms: number) => new Date(ms).toISOString().slice(0, 16);

/** Every 5 minutes over the asked span, 100 mg/dL, with one made-up reading of 138 at 1:05 pm. */
function glucose(start: number, end: number) {
  const out: Timeline['glucose'] = [];
  for (let t = Math.ceil(start / (5 * MIN)) * 5 * MIN; t <= end; t += 5 * MIN) {
    out.push({ t: iso(t), v: t === Date.UTC(2026, 11, 21, 13, 5) ? 138 : 100, lo: null, hi: null });
  }
  return out;
}

function timeline(start: string, end: string, extra: Partial<Timeline> = {}): Timeline {
  const s = Date.parse(`${start}Z`);
  const e = Date.parse(`${end}Z`);
  return {
    start,
    end,
    resolution: e - s <= 3 * 24 * HOUR ? 'raw' : 'hour',
    glucose: glucose(s, e),
    heart_rate: [],
    steps: [
      { start: '2026-12-21T10:00', end: '2026-12-21T11:00', steps: 1200 },
      { start: '2026-12-21T11:00', end: '2026-12-21T12:00', steps: 800 },
    ],
    meals: [
      {
        id: 7,
        t: '2026-12-21T12:30',
        description: 'Chicken salad, roll',
        kcal: 620,
        pre_mg_dl: 94,
        peak_mg_dl: 138,
        rise_mg_dl: 44,
      },
    ],
    workouts: [
      { start: '2026-12-21T10:00', end: '2026-12-21T10:52', activity: 'Run', source: 'garmin' },
    ],
    sleep: [
      {
        day: '2026-12-21',
        start: '2026-12-20T23:10',
        end: '2026-12-21T06:40',
        hours: 7.2,
        deep_hours: 1.4,
        rem_hours: 1.6,
        source: 'oura',
      },
      {
        day: '2026-12-20',
        start: null,
        end: null,
        hours: 6.5,
        deep_hours: null,
        rem_hours: null,
        source: 'garmin',
      },
    ],
    ...extra,
  };
}

let requested: URL[] = [];
let extraLayers: Partial<Timeline> = {};
let now = NOW;

async function renderTimeline(
  card: string,
  window = 'today',
  /** Home's now, the server's local time, as a route param. Without it the test fixes `now`. */
  homeNow?: string,
) {
  mockParams = homeNow ? { card, window, now: homeNow } : { card, window };
  const store = new TokenStore(memoryBackend());
  const session = new Session(store, 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const url = new URL(req.url);
    let payload: unknown = {};
    if (url.pathname === '/api/v1/timeline') {
      requested.push(url);
      payload = timeline(
        url.searchParams.get('start') ?? '',
        url.searchParams.get('end') ?? '',
        extraLayers,
      );
    }
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  const tree = () => (
    <GestureHandlerRootView>
      <SafeAreaProvider
        initialMetrics={{
          frame: { x: 0, y: 0, width: 390, height: 844 },
          insets: { top: 0, left: 0, right: 0, bottom: 0 },
        }}
      >
        <AuthProvider session={session} api={api}>
          <TimelineScreen now={homeNow ? undefined : now} chartWidth={WIDTH} />
        </AuthProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
  await render(tree());
  /** Render again, as the router does when the same screen gets new params. */
  return {
    rerender: (card2: string, window2 = 'today', homeNow2?: string) => {
      mockParams = homeNow2
        ? { card: card2, window: window2, now: homeNow2 }
        : { card: card2, window: window2 };
      return screen.rerender(tree());
    },
  };
}

/** Long enough for the debounced refetch to have gone out, if it were going to. */
const settle = () => act(() => new Promise((r) => setTimeout(r, 400)));

describe('TimelineScreen', () => {
  beforeEach(() => {
    requested = [];
    extraLayers = {};
    now = NOW;
    jest.requireMock('expo-router').router.navigate.mockClear();
  });

  it('starts at the range for the card and window', async () => {
    await renderTimeline('glucose', 'today');
    expect(await screen.findByRole('tab', { name: '24 h', selected: true })).toBeTruthy();
    await screen.findByTestId('timeline-glucose');
    expect(requested).toHaveLength(1);
    // The visible 24 hours plus the 3 days the overview strip shows; nothing after now.
    expect(requested[0]!.searchParams.get('start')).toBe('2026-12-18T13:40');
    expect(requested[0]!.searchParams.get('end')).toBe('2026-12-21T13:40');
    expect(screen.getByRole('header', { name: 'Glucose' })).toBeTruthy();
  });

  it('opened from 3 days, the overview strip shows the last 7 days', async () => {
    await renderTimeline('glucose', '3d');
    await screen.findByTestId('timeline-glucose');
    await settle();
    // Every reading for the 3 days, then hourly figures for the strip's 7 days.
    expect(requested).toHaveLength(2);
    expect(requested[0]!.searchParams.get('start')).toBe('2026-12-18T13:40');
    expect(requested[1]!.searchParams.get('start')).toBe('2026-12-14T13:40');
    expect(requested[1]!.searchParams.get('end')).toBe('2026-12-21T13:40');
    expect(screen.getByText('A wider view, the box is the part shown above')).toBeTruthy();
  });

  it('opens a Week card on 7 days', async () => {
    await renderTimeline('activity', '7d');
    expect(await screen.findByRole('tab', { name: '7 days', selected: true })).toBeTruthy();
  });

  it('range buttons change the window', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    expect(screen.getByRole('tab', { name: '6 h', selected: true })).toBeTruthy();
    expect(screen.getByText(/^Today 7:40 am to now, every reading/)).toBeTruthy();
    await settle();
    // The 48 hours already loaded cover the last 6.
    expect(requested).toHaveLength(1);
  });

  it('asks again when the view needs hourly data', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '7 days' }));
    await settle();
    expect(requested).toHaveLength(2);
    expect(requested[1]!.searchParams.get('start')).toBe('2026-11-21T13:40');
    expect(await screen.findByText(/to now, hourly averages/)).toBeTruthy();
  });

  it('draws meals, workouts and sleep on the glucose chart and lists the legend', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    const legend = screen.getByTestId('timeline-legend');
    for (const name of ['Glucose', 'Meal', 'Workout', 'Sleep', '70 to 140']) {
      expect(within(legend).getByText(name)).toBeTruthy();
    }
    expect(screen.getByTestId('meal-7')).toBeTruthy();
    expect(screen.getByTestId('workout-band-0')).toBeTruthy();
    expect(screen.getByTestId('sleep-band-0')).toBeTruthy();
    // A night without bedtimes has no band.
    expect(screen.queryByTestId('sleep-band-1')).toBeNull();
    expect(screen.getByText('Steps each hour')).toBeTruthy();
  });

  it('holding the chart shows the reading', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    const { left, plotW } = chartFrame(WIDTH, chartTextSize(Dimensions.get('window').fontScale));
    const at = Date.UTC(2026, 11, 21, 13, 5);
    const x = left + ((at - (NOW - 6 * HOUR)) / (6 * HOUR)) * plotW;
    await fireEvent(screen.getByTestId('timeline-glucose-hit'), 'responderGrant', {
      nativeEvent: { locationX: x, locationY: 40 },
    });
    const tip = screen.getByTestId('timeline-glucose-tip');
    expect(within(tip).getByText('138 mg/dL')).toBeTruthy();
    expect(within(tip).getByText(/^1:05 pm/)).toBeTruthy();
  });

  it('tapping a meal shows what was eaten and the rise', async () => {
    await renderTimeline('glucose', 'today');
    await fireEvent.press(await screen.findByTestId('meal-7'));
    expect(screen.getByText('Meal at 12:30 pm')).toBeTruthy();
    expect(
      screen.getByText('Chicken salad, roll. 620 kcal. Peak 138 mg/dL, a rise of 44 from 94.'),
    ).toBeTruthy();
  });

  it('lists the visible meals under the meals chart', async () => {
    await renderTimeline('meals', 'today');
    expect(await screen.findByTestId('meal-row-7')).toBeTruthy();
    expect(screen.getByText('12:30 pm')).toBeTruthy();
  });

  it('shows the visible data as a table', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    await fireEvent.press(screen.getByText('Show as a table'));
    expect(screen.getByText('Today 1:05 pm')).toBeTruthy();
    expect(screen.getByText('138')).toBeTruthy();
    // Only what is visible: 7:40 am is the first row, 7:35 am is not there.
    expect(screen.getByText('Today 7:40 am')).toBeTruthy();
    expect(screen.queryByText('Today 7:35 am')).toBeNull();
  });

  it('sleep hides the short ranges', async () => {
    await renderTimeline('sleep', 'today');
    expect(await screen.findByRole('tab', { name: '7 days', selected: true })).toBeTruthy();
    for (const name of ['6 h', '24 h', '3 days']) {
      expect(screen.queryByRole('tab', { name })).toBeNull();
    }
    expect(screen.getByRole('tab', { name: '30 days' })).toBeTruthy();
    expect(await screen.findByTestId('sleep-nights')).toBeTruthy();
    expect(within(screen.getByTestId('timeline-legend')).getByText('7 to 9 h')).toBeTruthy();
  });

  it('sleep splits each night into deep, REM and light', async () => {
    await renderTimeline('sleep', 'today');
    await screen.findByTestId('sleep-nights');
    for (const part of ['deep', 'rem', 'light']) {
      expect(screen.getByTestId(`sleep-${part}-2026-12-21`)).toBeTruthy();
      expect(screen.queryByTestId(`sleep-${part}-2026-12-20`)).toBeNull();
    }
    expect(screen.getByTestId('sleep-total-2026-12-20')).toBeTruthy();
    const legend = within(screen.getByTestId('timeline-legend'));
    for (const name of ['Deep', 'REM', 'Light', 'No stages recorded']) {
      expect(legend.getByText(name)).toBeTruthy();
    }
  });

  it('marks the 7 and 9 hour edges over the bars, so the band shows in dark mode', async () => {
    await renderTimeline('sleep', 'today');
    await screen.findByTestId('sleep-nights');
    expect(screen.getByTestId('sleep-band-edge-7')).toBeTruthy();
    expect(screen.getByTestId('sleep-band-edge-9')).toBeTruthy();
  });

  it('a night with no light sleep is still rounded at its top', async () => {
    extraLayers = {
      sleep: [
        {
          day: '2026-12-21',
          start: null,
          end: null,
          hours: 7,
          deep_hours: 3,
          rem_hours: 4,
          source: 'oura',
        },
      ],
    };
    await renderTimeline('sleep', 'today');
    await screen.findByTestId('sleep-nights');
    expect(screen.queryByTestId('sleep-light-2026-12-21')).toBeNull();
    const rem = screen.getByTestId('sleep-rem-2026-12-21');
    expect(rem.children.length).toBe(2); // the rounded top and the square base under it
  });

  it('holding a night shows its total, deep and REM sleep', async () => {
    await renderTimeline('sleep', 'today');
    await screen.findByTestId('sleep-nights');
    const { left, plotW } = chartFrame(WIDTH, chartTextSize(Dimensions.get('window').fontScale));
    await fireEvent(screen.getByTestId('timeline-sleep-hit'), 'responderGrant', {
      nativeEvent: { locationX: left + plotW, locationY: 40 },
    });
    const tip = within(screen.getByTestId('timeline-sleep-tip'));
    expect(tip.getByText('Asleep 7 h 12 m')).toBeTruthy();
    expect(tip.getByText('Deep 1 h 24 m, REM 1 h 36 m')).toBeTruthy();
  });

  it('the sleep table lists deep and REM sleep', async () => {
    await renderTimeline('sleep', 'today');
    await screen.findByTestId('sleep-nights');
    await fireEvent.press(screen.getByText('Show as a table'));
    expect(screen.getAllByText('Deep')).toHaveLength(2); // the legend and the column
    expect(screen.getByText('1 h 24 m')).toBeTruthy();
    expect(screen.getByText('1 h 36 m')).toBeTruthy();
  });

  it('activity leaves out heart rate when there is none', async () => {
    await renderTimeline('activity', 'today');
    expect(await screen.findByTestId('timeline-steps')).toBeTruthy();
    expect(screen.queryByTestId('timeline-heart_rate')).toBeNull();
    expect(screen.queryByText('Heart rate, bpm')).toBeNull();
  });

  it('activity draws heart rate when the phone sent some', async () => {
    extraLayers = {
      heart_rate: [
        { t: '2026-12-21T10:00', v: 120, lo: null, hi: null },
        { t: '2026-12-21T10:05', v: 140, lo: null, hi: null },
      ],
    };
    await renderTimeline('activity', 'today');
    expect(await screen.findByTestId('timeline-heart_rate')).toBeTruthy();
    expect(screen.getByText('Heart rate, bpm')).toBeTruthy();
  });

  it('clamps the window to now and 31 days', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    // Pinch out a long way: 24 hours times 64 would be 64 days.
    const pinch = createGestureController<{ scale: number; focalX: number }>('timeline-pinch');
    await act(() => pinch.begin());
    await act(() => pinch.activate());
    for (let i = 1; i <= 6; i++) await act(() => pinch.update({ scale: 0.5 ** i, focalX: 200 }));
    await act(() => pinch.end());
    expect(screen.getByText(/^Nov 20 1:40 pm to now, hourly averages/)).toBeTruthy();
    // Drag towards the future: the window stays ending now.
    const pan = createGestureController<{ translationX: number }>('timeline-pan');
    await act(() => pan.begin());
    await act(() => pan.activate());
    await act(() => pan.update({ translationX: -300 }));
    await act(() => pan.end());
    expect(screen.getByText(/^Nov 20 1:40 pm to now/)).toBeTruthy();
    await settle();
    for (const url of requested) {
      const start = Date.parse(`${url.searchParams.get('start')}Z`);
      const end = Date.parse(`${url.searchParams.get('end')}Z`);
      expect(end).toBeLessThanOrEqual(NOW);
      expect(Math.floor(end / 864e5) - Math.floor(start / 864e5)).toBeLessThan(31);
    }
    expect(requested.length).toBeGreaterThan(1);
  });

  it('dragging moves back in time', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    const { plotW } = chartFrame(WIDTH, chartTextSize(Dimensions.get('window').fontScale));
    const pan = createGestureController<{ translationX: number }>('timeline-pan');
    await act(() => pan.begin());
    await act(() => pan.activate());
    // A whole plot width to the right is one window width earlier.
    await act(() => pan.update({ translationX: plotW }));
    await act(() => pan.end());
    expect(screen.getByText(/^Dec 19 1:40 pm to Yesterday 1:40 pm, every reading/)).toBeTruthy();
    expect(screen.queryByRole('tab', { selected: true })).toBeNull();
  });

  it('starts over when opened again from another card', async () => {
    const view = await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    await view.rerender('sleep', 'today');
    expect(await screen.findByRole('tab', { name: '7 days', selected: true })).toBeTruthy();
    expect(await screen.findByTestId('sleep-nights')).toBeTruthy();
    expect(screen.queryByTestId('timeline-glucose')).toBeNull();
    expect(screen.getByRole('header', { name: 'Sleep' })).toBeTruthy();
    expect(requested.length).toBe(2);
  });

  it('starts over at the new now when the screen comes back into view', async () => {
    const view = await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    // Three hours later the person opens the same card again.
    now = NOW + 3 * HOUR;
    await view.rerender('glucose', 'today');
    await refocus();
    expect(await screen.findByRole('tab', { name: '24 h', selected: true })).toBeTruthy();
    expect(screen.getByText(/^Yesterday 4:40 pm to now, every reading/)).toBeTruthy();
    await screen.findByTestId('timeline-glucose');
    expect(requested[requested.length - 1]!.searchParams.get('end')).toBe('2026-12-21T16:40');
  });

  it('a quick drag pans and hides the reading', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    const { plotW } = chartFrame(WIDTH, chartTextSize(Dimensions.get('window').fontScale));
    await fireEvent(screen.getByTestId('timeline-glucose-hit'), 'responderGrant', {
      nativeEvent: { locationX: 200, locationY: 40 },
    });
    expect(screen.getByTestId('timeline-glucose-tip')).toBeTruthy();
    const pan = createGestureController<{ translationX: number }>('timeline-pan');
    await act(() => pan.begin());
    await act(() => pan.activate());
    await act(() => pan.update({ translationX: plotW }));
    expect(screen.getByText(/^Dec 19 1:40 pm to Yesterday 1:40 pm/)).toBeTruthy();
    expect(screen.queryByTestId('timeline-glucose-tip')).toBeNull();
    await act(() => pan.end());
  });

  it('holding then sliding moves the reading, not the chart', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    await fireEvent.press(screen.getByRole('tab', { name: '6 h' }));
    const { left, plotW } = chartFrame(WIDTH, chartTextSize(Dimensions.get('window').fontScale));
    const xAt = (t: number) => left + ((t - (NOW - 6 * HOUR)) / (6 * HOUR)) * plotW;
    const hit = screen.getByTestId('timeline-glucose-hit');
    await fireEvent(hit, 'responderGrant', {
      nativeEvent: { locationX: xAt(Date.UTC(2026, 11, 21, 12, 0)), locationY: 40 },
    });
    const pan = createGestureController<{ translationX: number }>('timeline-pan');
    await act(() => pan.begin());
    // Still for a moment, then sliding.
    await act(() => new Promise((r) => setTimeout(r, 350)));
    await act(() => pan.activate());
    await act(() => pan.update({ translationX: 40 }));
    await fireEvent(hit, 'responderMove', {
      nativeEvent: { locationX: xAt(Date.UTC(2026, 11, 21, 13, 5)), locationY: 40 },
    });
    expect(screen.getByText(/^Today 7:40 am to now/)).toBeTruthy();
    expect(within(screen.getByTestId('timeline-glucose-tip')).getByText('138 mg/dL')).toBeTruthy();
    await act(() => pan.end());
  });

  it('shades workouts in both activity panels and puts the time axis at the bottom', async () => {
    extraLayers = {
      heart_rate: [
        { t: '2026-12-21T10:00', v: 120, lo: null, hi: null },
        { t: '2026-12-21T10:05', v: 140, lo: null, hi: null },
      ],
    };
    await renderTimeline('activity', 'today');
    expect(await screen.findByTestId('timeline-heart_rate')).toBeTruthy();
    expect(screen.getByTestId('workout-steps-0')).toBeTruthy();
    expect(screen.getByTestId('workout-heart-0')).toBeTruthy();
    const axis = { includeHiddenElements: true };
    expect(
      within(screen.getByTestId('timeline-heart_rate')).getByTestId('time-axis', axis),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId('timeline-steps')).queryByTestId('time-axis', axis),
    ).toBeNull();
  });

  it("ends at the server's now from Home, not the device clock", async () => {
    // The phone reads 1:40 pm, the person's home zone 10:40 am.
    const device = jest
      .spyOn(Date, 'now')
      .mockReturnValue(NOW + new Date().getTimezoneOffset() * MIN);
    try {
      const view = await renderTimeline('glucose', 'today', '2026-12-21T10:40');
      await screen.findByTestId('timeline-glucose');
      expect(requested[0]!.searchParams.get('end')).toBe('2026-12-21T10:40');
      // An hour later the person comes back to the screen: the same gap, an hour on.
      device.mockReturnValue(NOW + HOUR + new Date().getTimezoneOffset() * MIN);
      await refocus();
      await settle();
      expect(requested[requested.length - 1]!.searchParams.get('end')).toBe('2026-12-21T11:40');
      // Opened again from Home with a fresh now.
      await view.rerender('glucose', 'today', '2026-12-21T12:05');
      await settle();
      expect(requested[requested.length - 1]!.searchParams.get('end')).toBe('2026-12-21T12:05');
    } finally {
      device.mockRestore();
    }
  });

  it('says why the steps panel is empty at hourly detail', async () => {
    extraLayers = { steps: [] };
    await renderTimeline('activity', 'today');
    await screen.findByTestId('timeline-steps');
    expect(
      screen.getByText('No hourly steps here. Garmin sends a daily total, choose 7 days.'),
    ).toBeTruthy();
  });

  it('says when there is no glucose in the window', async () => {
    extraLayers = { glucose: [] };
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    expect(screen.getByText('No glucose readings in this period.')).toBeTruthy();
    expect(screen.queryByText(/No hourly steps here/)).toBeNull();
  });

  it('has no empty notes when there is data', async () => {
    await renderTimeline('glucose', 'today');
    await screen.findByTestId('timeline-glucose');
    expect(screen.queryByText('No glucose readings in this period.')).toBeNull();
    expect(screen.queryByText(/No hourly steps here/)).toBeNull();
  });

  it('back goes Home', async () => {
    await renderTimeline('glucose', 'today');
    await fireEvent.press(await screen.findByRole('link', { name: 'Home' }));
    expect(jest.requireMock('expo-router').router.navigate).toHaveBeenCalledWith('/');
  });
});
