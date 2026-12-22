import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { AppState, Dimensions, Platform, type AppStateStatus } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import type {
  DashboardWithHighlights,
  Highlights,
  RecentCard,
  RecentView,
  SetupStatus,
} from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import HomeScreen from '@/screens/home/HomeScreen';

/** The screen's latest focus effect and its cleanup, to play leaving and coming back. */
const mockFocus: { effect?: () => void | (() => void); cleanup?: void | (() => void) } = {};

jest.mock('expo-router', () => {
  const { Text } = jest.requireActual('react-native');
  const { useEffect } = jest.requireActual('react');
  return {
    Link: ({ children }: { children: React.ReactNode }) => <Text>{children}</Text>,
    router: { push: jest.fn() },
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

/** Health Connect's live state, which a test can move from running to finished. */
const mockLive = {
  state: { running: false, sent: 0, sending: null, version: 0 },
  listeners: new Set<() => void>(),
  set(running: boolean) {
    this.state = { ...this.state, running, version: this.state.version + 1 };
    for (const l of this.listeners) l();
  },
};

jest.mock('@/health/hooks', () => {
  const { useSyncExternalStore } = jest.requireActual('react');
  return {
    useHealthConnectLive: () =>
      useSyncExternalStore(
        (l: () => void) => {
          mockLive.listeners.add(l);
          return () => mockLive.listeners.delete(l);
        },
        () => mockLive.state,
      ),
  };
});

/** Leave Home (another tab) and come back to it. */
const refocus = () =>
  act(() => {
    if (typeof mockFocus.cleanup === 'function') mockFocus.cleanup();
    mockFocus.cleanup = mockFocus.effect?.();
  });

const recentCalls = () => requested.filter((u) => u.includes('/recent')).length;
const dashboardCalls = () => requested.filter((u) => u.endsWith('/dashboard')).length;
const flush = () => act(() => new Promise((r) => setTimeout(r, 0)));

// All made-up data.
const DASHBOARD: DashboardWithHighlights = {
  sync: [
    {
      source: 'oura',
      label: 'Oura',
      brings: 'Sleep and readiness',
      last_success: '2026-12-05T08:00:00',
      last_error: null,
      fix: '',
      data_through: '2026-12-05',
      health: { level: 'ok', label: 'Healthy' },
    },
  ],
  glucose: {
    latest_reading: '2026-12-05T07:55',
    last_upload: '2026-12-05T09:00',
    stale: false,
    last_7_days: {
      start: '2026-11-29',
      end: '2026-12-05',
      readings: 2000,
      mean_mg_dl: 101.5,
      gmi_pct: 5.7,
      sd_mg_dl: 14.2,
      cv_pct: 14,
      time_70_140_pct: 94.2,
      time_70_145_pct: 95.6,
      time_above_180_pct: 0.4,
      time_below_70_pct: 0.9,
      max_mg_dl: 184,
      min_mg_dl: 62,
    },
  },
  recent_uploads: [
    {
      uploaded_at: '2026-12-05T09:00',
      kind: 'clarity_csv',
      filename: 'example.csv',
      size_bytes: 1000,
      status: 'ok',
      summary: '2000 readings added',
      error: '',
    },
  ],
  recent_doses: [
    { ts: '2026-12-04T08:00', drug: 'examplamide', dose_mg: 5, note: null, source: 'app' },
  ],
  schedule: '8:00 am, 8:00 pm (UTC)',
  next_sync: '2026-12-05T20:00:00+00:00',
};

const HIGHLIGHTS: Highlights = {
  window: { recent_days: 14, baseline_days: 90 },
  summary: {
    improving: 1,
    worse: 1,
    steady: 0,
    total: 2,
    text: 'One metric improved and one got worse.',
  },
  metrics: [
    {
      key: 'mean_glucose',
      label: 'Mean glucose',
      display: '98 mg/dL',
      unit: 'mg/dL',
      value: 98,
      baseline: 102.5,
      change: -4.5,
      direction: 'better',
      change_text: 'down 4.5 mg/dL from your previous 4 weeks',
      as_of: '2026-12-05',
      zone: { label: 'Typical without diabetes', level: 'good' },
      link: 'charts/glucose',
      spark: [
        ['2026-11-22', 101],
        ['2026-11-29', 99],
        ['2026-12-05', 98],
      ],
    },
    {
      key: 'tir',
      label: 'Glucose in range',
      display: '94%',
      unit: '%',
      value: 94,
      baseline: 92,
      change: 2,
      direction: 'better',
      change_text: 'up 2 from your previous 4 weeks',
      as_of: '2026-12-05',
      zone: null,
      link: 'charts/glucose',
      spark: [],
    },
    {
      key: 'resting_hr',
      label: 'Resting heart rate',
      display: '62 bpm',
      unit: 'bpm',
      value: 62,
      baseline: 59,
      change: 3,
      direction: 'worse',
      change_text: 'up 3 bpm from your previous 4 weeks',
      as_of: '2026-12-05',
      zone: null,
      link: 'charts/body',
      spark: [],
    },
  ],
};

function recentCard(
  key: RecentCard['key'],
  title: string,
  headlineDisplay: string,
  extra: Partial<RecentCard> = {},
): RecentCard {
  return {
    key,
    title,
    cells: [
      { label: 'Today', value: 1, display: headlineDisplay, note: '' },
      { label: '3 days', value: 1, display: '3d value', note: '' },
      { label: '7 days', value: 1, display: '7d value', note: '' },
      { label: '30 days', value: 1, display: '30d value', note: '' },
    ],
    headline: 0,
    verdict: null,
    verdict_text: '',
    footnote: '',
    series: [],
    ...extra,
  };
}

function recentView(window: RecentView['window'], summary: string, cards?: RecentCard[]) {
  const headline = { today: 0, '3d': 1, '7d': 2 }[window];
  return {
    window,
    as_of: '2026-12-05T13:40',
    summary,
    warning: null,
    cards: cards ?? [
      recentCard('glucose', 'Glucose', '96%', {
        headline,
        verdict: 'better',
        verdict_text: 'better',
        series: [
          ['2026-12-05T08:00', 98],
          ['2026-12-05T09:00', 101],
        ],
      }),
      recentCard('sleep', 'Sleep', '7.4 h', { headline, verdict: 'worse', verdict_text: 'worse' }),
      recentCard('activity', 'Activity', '4,100 steps', {
        headline,
        verdict: 'more',
        verdict_text: 'more than usual',
      }),
      recentCard('meals', 'Meals', '1,200 kcal', {
        headline,
        verdict: 'less',
        verdict_text: 'less than usual',
      }),
    ],
  } as RecentView;
}

const RECENT: Record<string, RecentView> = {
  today: recentView('today', 'A calm start to the day.'),
  '3d': recentView('3d', 'The last three days look steady.'),
  '7d': recentView('7d', 'The week is trending better.'),
};

let requested: string[] = [];

type Tree = { props: Record<string, any>; children?: Tree[] };
function findProp(node: Tree, prop: string): Tree | undefined {
  if (node.props?.[prop]) return node;
  for (const c of node.children ?? []) {
    if (typeof c === 'object') {
      const hit = findProp(c, prop);
      if (hit) return hit;
    }
  }
  return undefined;
}
function find(node: Tree, id: string): Tree | undefined {
  if (node.props?.testID === id) return node;
  for (const c of node.children ?? []) {
    if (typeof c === 'object') {
      const hit = find(c, id);
      if (hit) return hit;
    }
  }
  return undefined;
}

const SETUP: SetupStatus = {
  done: true,
  card_hidden: false,
  items: [
    { key: 'profile', title: 'Fill in your profile', done: true, link: 'setup/profile' },
    { key: 'source', title: 'Connect a source', done: false, link: 'setup/source' },
    { key: 'phone', title: 'Connect your phone', done: true, link: 'setup/source' },
    { key: 'claude', title: 'Add healthsync to Claude', done: false, link: 'setup/claude' },
  ],
};
/** What GET /api/v1/setup answers in a test, and the bodies posted to it. */
let setupStatus: SetupStatus = SETUP;
let setupPosts: unknown[] = [];
let failSetupPost = false;
let failSetupGet = false;

function renderHome(
  body: unknown,
  recent: Record<string, RecentView> = RECENT,
  /** Windows whose /recent request fails or never answers. */
  trouble: { fail?: string[]; hang?: string[] } = {},
) {
  const store = new TokenStore(memoryBackend());
  const session = new Session(store, 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const url = req.url;
    requested.push(url);
    if (url.endsWith('/api/v1/setup')) {
      if ((req.method === 'POST' && failSetupPost) || (req.method === 'GET' && failSetupGet)) {
        return new Response(
          JSON.stringify({ error: { code: 'invalid', message: 'Could not hide it.' } }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (req.method === 'POST') setupPosts.push(await req.json());
      return new Response(JSON.stringify(setupStatus), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    const win = new URL(url).searchParams.get('window') ?? '';
    if (url.includes('/api/v1/recent') && trouble.hang?.includes(win)) {
      return new Promise<Response>(() => {});
    }
    if (url.includes('/api/v1/recent') && trouble.fail?.includes(win)) {
      return new Response(
        JSON.stringify({ error: { code: 'invalid', message: 'Week is unavailable.' } }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      );
    }
    const payload = url.endsWith('/api/v1/dashboard')
      ? body
      : url.includes('/api/v1/recent')
        ? recent[new URL(url).searchParams.get('window') ?? 'today']
        : url.endsWith('/api/v1/me')
          ? { name: 'Sam Example', role: 'member', is_admin: false }
          : {};
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  return render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <HomeScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
}

describe('HomeScreen', () => {
  beforeEach(() => {
    requested = [];
    setupStatus = SETUP;
    setupPosts = [];
    failSetupPost = false;
    failSetupGet = false;
    jest.requireMock('expo-router').router.push.mockClear();
  });

  describe('the setup card', () => {
    const android = Platform.OS;
    afterEach(() => {
      Platform.OS = android;
    });

    it('is one line, "2 of 4 done", with a link to the first open item', async () => {
      Platform.OS = 'android';
      await renderHome(DASHBOARD);
      expect(await screen.findByText('Finish setting up, 2 of 4 done')).toBeTruthy();
      // Not a list of items.
      expect(screen.queryByText('Add healthsync to Claude')).toBeNull();
      await fireEvent.press(screen.getByText('Next, Connect a source'));
      const { router } = jest.requireMock('expo-router');
      expect(router.push).toHaveBeenCalledWith({
        pathname: '/setup',
        params: { step: 'source' },
      });
    });

    it('says Continue when nothing is done yet, and leads to the first item', async () => {
      setupStatus = { ...SETUP, items: SETUP.items.map((i) => ({ ...i, done: false })) };
      await renderHome(DASHBOARD);
      await fireEvent.press(await screen.findByText('Continue'));
      const { router } = jest.requireMock('expo-router');
      expect(router.push).toHaveBeenCalledWith({
        pathname: '/setup',
        params: { step: 'profile' },
      });
    });

    it('sits below the summary and above the recent cards, and shows when done is true', async () => {
      expect(SETUP.done).toBe(true);
      await renderHome(DASHBOARD);
      await screen.findByTestId('setup-card');
      // The recent block reads summary, caption, setup card, then the cards.
      const block = screen.toJSON() as unknown as Tree;
      const recent = find(block, 'recent')!;
      expect(recent.children![2]!.props.testID).toBe('setup-card');
      expect(JSON.stringify(recent.children![0])).toContain('A calm start to the day.');
      expect(JSON.stringify(recent.children![3])).toContain('recent-glucose');
    });

    it('skips the phone item off Android, and counts out of 3', async () => {
      Platform.OS = 'ios';
      setupStatus = {
        ...SETUP,
        items: SETUP.items.map((i) =>
          i.key === 'phone' || i.key === 'source' ? { ...i, done: i.key === 'source' } : i,
        ),
      };
      await renderHome(DASHBOARD);
      expect(await screen.findByText('Finish setting up, 2 of 3 done')).toBeTruthy();
      // The phone item is open but not shown, so the first open one is Claude.
      expect(screen.getByText('Next, Add healthsync to Claude')).toBeTruthy();
    });

    it('stays with an error when Hide fails', async () => {
      Platform.OS = 'android';
      await renderHome(DASHBOARD);
      failSetupPost = true;
      await fireEvent.press(await screen.findByTestId('setup-hide'));
      await flush();
      expect(await screen.findByText('Could not hide it.')).toBeTruthy();
      expect(screen.getByText('Finish setting up, 2 of 4 done')).toBeTruthy();
    });

    it('shows no card when /setup fails, and Home still works', async () => {
      failSetupGet = true;
      await renderHome(DASHBOARD);
      expect(await screen.findByText('A calm start to the day.')).toBeTruthy();
      expect(screen.queryByTestId('setup-card')).toBeNull();
    });

    it('reloads on pull to refresh', async () => {
      await renderHome(DASHBOARD);
      await screen.findByText('A calm start to the day.');
      const before = requested.filter((u) => u.endsWith('/api/v1/setup')).length;
      const scroll = findProp(screen.toJSON() as unknown as Tree, 'refreshControl')!;
      await act(async () => {
        await scroll.props.refreshControl.props.onRefresh();
      });
      await flush();
      expect(requested.filter((u) => u.endsWith('/api/v1/setup')).length).toBe(before + 1);
    });

    it('hides for good: posts card_hidden and the card goes', async () => {
      await renderHome(DASHBOARD);
      await fireEvent.press(await screen.findByTestId('setup-hide'));
      await flush();
      expect(setupPosts).toEqual([{ card_hidden: true }]);
      expect(screen.queryByText('Finish setting up')).toBeNull();
    });

    it('is absent when it was hidden', async () => {
      setupStatus = { ...SETUP, card_hidden: true };
      await renderHome(DASHBOARD);
      await screen.findByText('A calm start to the day.');
      expect(screen.queryByText('Finish setting up')).toBeNull();
    });

    it('is absent when every shown item is done', async () => {
      Platform.OS = 'ios';
      setupStatus = {
        ...SETUP,
        items: SETUP.items.map((i) => ({ ...i, done: i.key !== 'phone' })),
      };
      await renderHome(DASHBOARD);
      await screen.findByText('A calm start to the day.');
      expect(screen.queryByText('Finish setting up')).toBeNull();
    });

    it('reloads when Home comes back into view, even under a minute after loading', async () => {
      Platform.OS = 'android';
      await renderHome(DASHBOARD);
      await screen.findByText('Finish setting up, 2 of 4 done');
      setupStatus = {
        ...SETUP,
        items: SETUP.items.map((i) => (i.key === 'source' ? { ...i, done: true } : i)),
      };
      await refocus();
      await flush();
      expect(await screen.findByText('Finish setting up, 3 of 4 done')).toBeTruthy();
    });
  });

  it('opens on Today with the four cards and the summary', async () => {
    await renderHome(DASHBOARD);
    expect(await screen.findByText('A calm start to the day.')).toBeTruthy();
    for (const label of ['Today', '3 days', 'Week']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(screen.getByRole('tab', { name: 'Today', selected: true })).toBeTruthy();
    for (const title of ['Glucose', 'Sleep', 'Activity', 'Meals']) {
      expect(screen.getByText(title)).toBeTruthy();
    }
    expect(screen.getByText('96%')).toBeTruthy();
    expect(
      screen.getByText('Today, as of 1:40 pm. Arrows compare with your last 30 days.'),
    ).toBeTruthy();
    // Glucose and sleep each draw a sparkline, only glucose has points.
    await fireEvent(screen.getByTestId('recent-glucose-spark'), 'layout', {
      nativeEvent: { layout: { width: 301.6, height: 36, x: 0, y: 0 } },
    });
    expect(screen.getAllByTestId('sparkline', { includeHiddenElements: true })).toHaveLength(1);
  });

  it('lays the cells in one row when they fit and two columns when they do not', async () => {
    const window = Dimensions.get('window');
    Dimensions.set({ window: { ...window, fontScale: 1 }, screen: Dimensions.get('screen') });
    await renderHome(DASHBOARD);
    await screen.findByText('96%');
    const layout = (width: number) => ({
      nativeEvent: { layout: { width, height: 80, x: 0, y: 0 } },
    });
    const widthOf = () =>
      Math.round(
        (
          screen.getByTestId('recent-glucose-cell-0').props.style.flat(2) as { width?: number }[]
        ).find((x) => x && x.width !== undefined)!.width!,
      );
    await fireEvent(screen.getByTestId('recent-glucose-cells'), 'layout', layout(600));
    expect(widthOf()).toBe(Math.round((600 - 8 * 3) / 4));
    await fireEvent(screen.getByTestId('recent-glucose-cells'), 'layout', layout(240));
    expect(widthOf()).toBe(116);
    expect(screen.getByText('96%').props.numberOfLines).toBeUndefined();
    Dimensions.set({ window, screen: Dimensions.get('screen') });
  });

  it('switches to two columns when a value wraps, and stays there', async () => {
    const window = Dimensions.get('window');
    Dimensions.set({ window: { ...window, fontScale: 1 }, screen: Dimensions.get('screen') });
    await renderHome(DASHBOARD);
    await screen.findByText('96%');
    const layout = (width: number) => ({
      nativeEvent: { layout: { width, height: 80, x: 0, y: 0 } },
    });
    const cellsWidth = () => {
      const style = screen.getByTestId('recent-glucose-cell-0').props.style.flat(2) as {
        width?: number;
      }[];
      return Math.round(style.find((x) => x && x.width !== undefined)!.width!);
    };
    const cells = screen.getByTestId('recent-glucose-cells');
    await fireEvent(cells, 'layout', layout(600));
    expect(cellsWidth()).toBe(144);
    // One line each keeps four columns.
    await fireEvent(screen.getByTestId('recent-glucose-value-1'), 'textLayout', {
      nativeEvent: { lines: [{}] },
    });
    expect(cellsWidth()).toBe(144);
    // A wrapped label switches the card to two columns.
    await fireEvent(screen.getByTestId('recent-glucose-label-2'), 'textLayout', {
      nativeEvent: { lines: [{}, {}] },
    });
    expect(cellsWidth()).toBe(296);
    // Narrower or the same width does not flip back; much wider retries.
    await fireEvent(cells, 'layout', layout(500));
    expect(cellsWidth()).toBe(246);
    await fireEvent(cells, 'layout', layout(600));
    expect(cellsWidth()).toBe(296);
    await fireEvent(cells, 'layout', layout(700));
    expect(cellsWidth()).toBe(169);
    Dimensions.set({ window, screen: Dimensions.get('screen') });
  });

  it('stretches the sparkline to the card', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('96%');
    expect(screen.queryByTestId('sparkline', { includeHiddenElements: true })).toBeNull();
    await fireEvent(screen.getByTestId('recent-glucose-spark'), 'layout', {
      nativeEvent: { layout: { width: 301.6, height: 36, x: 0, y: 0 } },
    });
    const svg = screen.getByTestId('sparkline', { includeHiddenElements: true }).children[0];
    expect((svg as unknown as { props: { width: number } }).props.width).toBe(301);
  });

  it('marks the headline cell as selected', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('96%');
    expect(screen.getByTestId('recent-glucose-cell-0').props.accessibilityState).toEqual({
      selected: true,
    });
    expect(screen.getByTestId('recent-glucose-cell-1').props.accessibilityState).toEqual({
      selected: false,
    });
  });

  it('switching to Week asks for 7d', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('A calm start to the day.');
    await fireEvent.press(screen.getByRole('tab', { name: 'Week' }));
    expect(await screen.findByText('The week is trending better.')).toBeTruthy();
    expect(requested.some((u) => u.includes('window=7d'))).toBe(true);
    expect(screen.getByRole('tab', { name: 'Week', selected: true })).toBeTruthy();
  });

  it('tapping a card opens its timeline', async () => {
    await renderHome(DASHBOARD);
    await fireEvent.press(await screen.findByTestId('recent-glucose'));
    const { router } = jest.requireMock('expo-router');
    expect(router.push).toHaveBeenCalledWith({
      pathname: '/timeline/[card]',
      params: { card: 'glucose', window: 'today', now: '2026-12-05T13:40' },
    });
  });

  it("sends the server's now moved on by the time since it loaded", async () => {
    const clock = jest.spyOn(Date, 'now');
    const t0 = Date.UTC(2026, 11, 5, 18, 40);
    clock.mockReturnValue(t0);
    try {
      await renderHome(DASHBOARD);
      const card = await screen.findByTestId('recent-glucose');
      clock.mockReturnValue(t0 + 5 * 60_000 + 20_000);
      await fireEvent.press(card);
      const { router } = jest.requireMock('expo-router');
      expect(router.push).toHaveBeenLastCalledWith({
        pathname: '/timeline/[card]',
        params: { card: 'glucose', window: 'today', now: '2026-12-05T13:45' },
      });
    } finally {
      clock.mockRestore();
    }
  });

  it('reloads when Home comes back into view, unless it loaded under a minute ago', async () => {
    const clock = jest.spyOn(Date, 'now');
    const t0 = Date.UTC(2026, 11, 5, 18, 40);
    clock.mockReturnValue(t0);
    try {
      await renderHome(DASHBOARD);
      await screen.findByText('A calm start to the day.');
      await flush();
      const [recent, dash] = [recentCalls(), dashboardCalls()];
      expect(recent).toBe(1); // the first focus does not load twice
      clock.mockReturnValue(t0 + 30_000);
      await refocus();
      await flush();
      expect(recentCalls()).toBe(recent);
      clock.mockReturnValue(t0 + 61_000);
      await refocus();
      await flush();
      expect(recentCalls()).toBe(recent + 1);
      expect(dashboardCalls()).toBe(dash + 1);
    } finally {
      clock.mockRestore();
    }
  });

  it('reloads when the app comes back to the foreground', async () => {
    const handlers: ((s: AppStateStatus) => void)[] = [];
    const original = AppState.addEventListener;
    AppState.addEventListener = ((_: string, h: (s: AppStateStatus) => void) => {
      handlers.push(h);
      return { remove: () => {} };
    }) as never;
    const clock = jest.spyOn(Date, 'now');
    const t0 = Date.UTC(2026, 11, 5, 18, 40);
    clock.mockReturnValue(t0);
    try {
      await renderHome(DASHBOARD);
      await screen.findByText('A calm start to the day.');
      await flush();
      const before = recentCalls();
      clock.mockReturnValue(t0 + 10 * 60_000);
      await act(() => handlers.forEach((h) => h('background')));
      await flush();
      expect(recentCalls()).toBe(before);
      await act(() => handlers.forEach((h) => h('active')));
      await flush();
      expect(recentCalls()).toBe(before + 1);
    } finally {
      AppState.addEventListener = original;
      clock.mockRestore();
    }
  });

  it('reloads as soon as a Health Connect sync finishes', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('A calm start to the day.');
    await flush();
    const before = recentCalls();
    await act(() => mockLive.set(true));
    await flush();
    expect(recentCalls()).toBe(before);
    await act(() => mockLive.set(false));
    await flush();
    expect(recentCalls()).toBe(before + 1);
    expect(dashboardCalls()).toBeGreaterThan(1);
  });

  it('writes each verdict in words with an arrow', async () => {
    await renderHome(DASHBOARD);
    expect(await screen.findByText('▲ better')).toBeTruthy();
    expect(screen.getByText('▼ worse')).toBeTruthy();
    expect(screen.getByText('▲ more than usual')).toBeTruthy();
    expect(screen.getByText('▼ less than usual')).toBeTruthy();
  });

  it('shows a usual verdict and none when the verdict is null', async () => {
    const cards = [
      recentCard('glucose', 'Glucose', '96%', { verdict: 'usual', verdict_text: 'usual' }),
      recentCard('sleep', 'Sleep', '7.4 h'),
    ];
    await renderHome(DASHBOARD, { today: recentView('today', 'Quiet.', cards) } as never);
    expect(await screen.findByText('● usual')).toBeTruthy();
    expect(screen.queryByText(/▲|▼/)).toBeNull();
  });

  it('shows the warning only when there is one', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('A calm start to the day.');
    expect(screen.queryByText('Glucose has not synced for 3 hours.')).toBeNull();
    await screen.unmount();
    const warned = {
      ...RECENT.today,
      warning: { source: 'Glucose', text: 'Glucose has not synced for 3 hours.' },
    } as RecentView;
    await renderHome(DASHBOARD, { today: warned } as never);
    expect(await screen.findByText('Glucose has not synced for 3 hours.')).toBeTruthy();
  });

  it('no longer shows Connections or Recent uploads', async () => {
    await renderHome({ ...DASHBOARD, highlights: HIGHLIGHTS });
    await screen.findByText('Recent doses');
    expect(screen.queryByText('Recent uploads')).toBeNull();
    expect(screen.queryByText('Connections')).toBeNull();
  });

  it('keeps the other highlight tiles, recent doses and the readout link', async () => {
    await renderHome({ ...DASHBOARD, highlights: HIGHLIGHTS });
    expect(await screen.findByTestId('highlight-resting_hr')).toBeTruthy();
    expect(screen.getByTestId('highlight-mean_glucose')).toBeTruthy();
    expect(screen.getByText('↑ up 3 bpm from your previous 4 weeks, worse')).toBeTruthy();
    // Glucose in range is now the Glucose card.
    expect(screen.queryByTestId('highlight-tir')).toBeNull();
    expect(screen.getByText('Recent doses')).toBeTruthy();
    expect(screen.getByText('examplamide 5 mg')).toBeTruthy();
    expect(screen.getByText('Open the readout')).toBeTruthy();
  });

  it('shows the next dose with a link to Doses', async () => {
    await renderHome({
      ...DASHBOARD,
      next_dose: {
        id: 7,
        drug: 'examplamide',
        next_due: '2026-12-13T08:00',
        next_due_at: '2026-12-13T08:00:00-05:00',
        next_due_text: 'Sunday 8:00 am',
        state: 'overdue',
        seconds_until_next: -20000,
        last_dose: '2026-12-03T08:00',
        summary: 'Overdue by 5 hours 33 minutes, due Sunday 8:00 am',
      },
    });
    const line = await screen.findByTestId('next-dose');
    expect(screen.getByText('examplamide, Sunday 8:00 am, overdue')).toBeTruthy();
    expect(screen.getByText('Next dose')).toBeTruthy();
    const { router } = jest.requireMock('expo-router');
    await fireEvent.press(line);
    expect(router.push).toHaveBeenCalledWith('/doses');
  });

  it('has no next dose line without schedules', async () => {
    await renderHome(DASHBOARD);
    expect(await screen.findByText('Recent doses')).toBeTruthy();
    expect(screen.queryByTestId('next-dose')).toBeNull();
  });

  it('names the headline cell in the card label', async () => {
    await renderHome(DASHBOARD);
    const card = await screen.findByTestId('recent-glucose');
    expect(card.props.accessibilityLabel).toContain('Today 96%, headline');
    expect(card.props.accessibilityLabel).not.toContain('3 days 3d value, headline');
  });

  it('shows the error, not stale cards, when the new window fails', async () => {
    await renderHome(DASHBOARD, RECENT, { fail: ['7d'] });
    await screen.findByText('A calm start to the day.');
    await fireEvent.press(screen.getByRole('tab', { name: 'Week' }));
    expect(await screen.findByText('Week is unavailable.')).toBeTruthy();
    expect(screen.queryByTestId('recent-glucose')).toBeNull();
    expect(screen.queryByText('A calm start to the day.')).toBeNull();
  });

  it('dims the cards while the new window loads and opens the data window', async () => {
    await renderHome(DASHBOARD, RECENT, { hang: ['7d'] });
    await screen.findByText('A calm start to the day.');
    await fireEvent.press(screen.getByRole('tab', { name: 'Week' }));
    const flat = (n: { props: { style?: unknown } }) =>
      Object.assign({}, ...[n.props.style].flat(5).filter(Boolean));
    expect(flat(screen.getByTestId('recent')).opacity).toBeLessThan(1);
    await fireEvent.press(screen.getByTestId('recent-glucose'));
    const { router } = jest.requireMock('expo-router');
    expect(router.push).toHaveBeenCalledWith({
      pathname: '/timeline/[card]',
      params: { card: 'glucose', window: 'today', now: '2026-12-05T13:40' },
    });
  });

  it('pull to refresh reloads the recent view', async () => {
    await renderHome(DASHBOARD);
    await screen.findByText('A calm start to the day.');
    const before = requested.filter((u) => u.includes('/recent')).length;
    await fireEvent(screen.getByText('Recent doses'), 'refresh');
    expect(requested.filter((u) => u.includes('/recent')).length).toBe(before + 1);
  });

  it('shows the server error when the dashboard fails', async () => {
    const store = new TokenStore(memoryBackend());
    const session = new Session(store, 'http://test.invalid');
    const api = createApiClient(
      'http://test.invalid',
      session,
      async () =>
        new Response(
          JSON.stringify({ error: { code: 'invalid', message: 'Something is wrong.' } }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    await render(
      <SafeAreaProvider
        initialMetrics={{
          frame: { x: 0, y: 0, width: 390, height: 844 },
          insets: { top: 0, left: 0, right: 0, bottom: 0 },
        }}
      >
        <AuthProvider session={session} api={api}>
          <HomeScreen />
        </AuthProvider>
      </SafeAreaProvider>,
    );
    expect(await screen.findByText('Something is wrong.')).toBeTruthy();
    expect(screen.getAllByText('Try again')).toHaveLength(1);
  });
});
