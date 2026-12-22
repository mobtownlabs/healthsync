import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { ScrollView } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import body from '@/charts/__fixtures__/body.json';
import ChartsScreen from '@/screens/ChartsScreen';

const mockSetParams = jest.fn();
let mockParams: Record<string, string | undefined> = {};
jest.mock('expo-router', () => ({
  router: { push: jest.fn(), setParams: (p: unknown) => mockSetParams(p) },
  Redirect: () => null,
  Link: ({ children }: { children: unknown }) => children,
  useLocalSearchParams: () => mockParams,
}));

async function renderCharts(params: Record<string, string | undefined>) {
  mockParams = params;
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    const payload =
      path === '/api/v1/charts'
        ? [
            { key: 'glucose', label: 'Glucose' },
            { key: 'body', label: 'Body and fitness' },
          ]
        : { specs: body, last_synced: null, empty_message: '' };
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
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
        <ChartsScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
}

const layout = (y: number) => ({ nativeEvent: { layout: { x: 0, y, width: 390, height: 300 } } });

describe('a home tile opening its chart', () => {
  beforeEach(() => {
    jest.useFakeTimers();
    mockSetParams.mockClear();
  });
  afterEach(() => jest.useRealTimers());

  it('scrolls to the chart, again as the charts above it draw, then lets go', async () => {
    const scrollTo = jest.spyOn(ScrollView.prototype, 'scrollTo').mockImplementation(() => {});
    await renderCharts({ tab: 'body', chart: 'hrv' });
    const target = await screen.findByTestId('chart-hrv');
    await fireEvent(target, 'layout', layout(900));
    await fireEvent(target, 'layout', layout(1500)); // the charts above drew and grew
    const ys = scrollTo.mock.calls.map((c) => (c[0] as { y: number }).y);
    expect(ys).toHaveLength(2);
    expect(ys[1]! - ys[0]!).toBe(600);
    expect(mockSetParams).not.toHaveBeenCalled();
    await act(async () => {
      jest.advanceTimersByTime(1500);
    });
    expect(mockSetParams).toHaveBeenCalledWith({ chart: undefined });
    scrollTo.mockRestore();
  });
});
