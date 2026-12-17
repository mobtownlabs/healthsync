import { fireEvent, render, screen } from '@testing-library/react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import type { DashboardWithHighlights, Highlights } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import HomeScreen from '@/screens/home/HomeScreen';

jest.mock('expo-router', () => {
  const { Text } = jest.requireActual('react-native');
  return {
    Link: ({ children }: { children: React.ReactNode }) => <Text>{children}</Text>,
    router: { push: jest.fn() },
  };
});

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

function renderHome(body: unknown) {
  const store = new TokenStore(memoryBackend());
  const session = new Session(store, 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const url = req.url;
    const payload = url.endsWith('/api/v1/dashboard')
      ? body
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
  it('shows the highlights summary and a tile per metric when present', async () => {
    await renderHome({ ...DASHBOARD, highlights: HIGHLIGHTS });

    expect(await screen.findByText('One metric improved and one got worse.')).toBeTruthy();
    expect(screen.getByTestId('highlights')).toBeTruthy();
    expect(screen.queryByTestId('glucose-fallback')).toBeNull();
    expect(screen.getByText('Last 14 days against the 90 days before.')).toBeTruthy();

    expect(screen.getByText('98 mg/dL')).toBeTruthy();
    expect(screen.getByText('↓ down 4.5 mg/dL from your previous 4 weeks, better')).toBeTruthy();
    expect(screen.getByText('Typical without diabetes')).toBeTruthy();
    expect(screen.getByText('↑ up 3 bpm from your previous 4 weeks, worse')).toBeTruthy();
    // One sparkline: the second metric has no points.
    expect(screen.getAllByTestId('sparkline', { includeHiddenElements: true })).toHaveLength(1);
    expect(
      screen.getByLabelText(
        /Mean glucose, 98 mg\/dL, down 4\.5 mg\/dL from your previous 4 weeks, better/,
      ),
    ).toBeTruthy();

    // The sections below the tiles.
    expect(screen.getByText('Connections')).toBeTruthy();
    expect(screen.getByText('Recent uploads')).toBeTruthy();
    expect(screen.getByText('Recent doses')).toBeTruthy();
    expect(screen.getByText('examplamide 5 mg')).toBeTruthy();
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
    expect(await screen.findByText('Recent uploads')).toBeTruthy();
    expect(screen.queryByTestId('next-dose')).toBeNull();
  });

  it('falls back to glucose freshness when the server sends no highlights', async () => {
    await renderHome(DASHBOARD);

    expect(await screen.findByTestId('glucose-fallback')).toBeTruthy();
    expect(screen.queryByTestId('highlights')).toBeNull();
    expect(screen.getByText('101.5 mg/dL')).toBeTruthy();
    expect(screen.getByText('Healthy')).toBeTruthy();
    expect(screen.getByText('Recent uploads')).toBeTruthy();
  });

  it('treats empty highlights like missing ones', async () => {
    await renderHome({ ...DASHBOARD, highlights: { ...HIGHLIGHTS, metrics: [] } });
    expect(await screen.findByTestId('glucose-fallback')).toBeTruthy();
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
  });
});
