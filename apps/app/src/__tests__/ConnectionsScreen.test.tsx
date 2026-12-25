import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as WebBrowser from 'expo-web-browser';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { confirmAction } from '@/lib/confirm';
import { stravaParams } from '@/components/connections';
import ConnectionsScreen from '@/screens/ConnectionsScreen';

jest.mock('expo-router', () => ({
  router: { push: jest.fn() },
  Link: ({ children }: { children: unknown }) => children,
}));
jest.mock('expo-linking', () => ({
  openURL: jest.fn(),
  // The real parse needs the native Constants module, so read the query the same way here.
  parse: (url: string) => ({
    queryParams: Object.fromEntries(new URL(url).searchParams.entries()),
  }),
}));
jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));
jest.mock('@/lib/confirm', () => ({ confirmAction: jest.fn(async () => true) }));

type Call = { method: string; path: string; body: unknown };

type Over = { strava_available: boolean; strava: boolean; libre?: boolean };

function connections(over: Over) {
  return {
    connected: {
      oura: false,
      garmin: false,
      garmin_bp: false,
      libre: over.libre ?? false,
      strava: over.strava,
    },
    strava_available: over.strava_available,
    health: {
      ...(over.strava ? { strava: { level: 'ok', label: 'Syncing' } } : {}),
      ...(over.libre ? { libre: { level: 'ok', label: 'Healthy' } } : {}),
    },
    status: {
      ...(over.strava
        ? { strava: { last_success: '2026-12-10T12:00:00+00:00', last_error: null } }
        : {}),
      ...(over.libre
        ? { libre: { last_success: '2026-12-10T12:00:00+00:00', last_error: null } }
        : {}),
    },
    claude: { connected: false, clients: 0, assistants: [] },
    assistant_guides: [],
    libre_guide: {
      steps: ['Install LibreLinkUp from the App Store.', 'Come back here and sign in.'],
      notes: ['The LibreLinkUp account must follow only you.'],
    },
    garmin_bp_code_pending: false,
    next_sync: '2026-12-11T06:00:00+00:00',
    mcp_url: 'https://example.invalid/mcp',
  };
}

async function renderScreen(over: Over) {
  const calls: Call[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    const body =
      req.method === 'GET'
        ? null
        : await req
            .clone()
            .json()
            .catch(() => null);
    calls.push({ method: req.method, path, body });
    const reply = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    if (path === '/api/v1/connections') return reply(connections(over));
    if (path === '/api/v1/connections/strava/start')
      return reply({ url: 'https://strava.example.invalid/authorize' });
    if (path === '/api/v1/connections/strava/finish')
      return reply({ message: 'Strava connected. Pulling your workouts.' });
    if (path === '/api/v1/connections/strava') return reply({ message: 'Strava disconnected.' });
    if (path === '/api/v1/connections/libre/start') {
      const sent = body as { password?: string } | null;
      if (sent?.password === 'wrong')
        return new Response(
          JSON.stringify({
            error: {
              code: 'libre_login_failed',
              message: 'LibreLinkUp did not accept that email and password.',
            },
          }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        );
      return reply({ message: 'Libre connected.' });
    }
    if (path === '/api/v1/connections/libre') return reply({ message: 'Libre disconnected.' });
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
        <ConnectionsScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  return calls;
}

/** The list is read again after a change. Let that and the busy state settle before the test ends. */
async function settled(calls: Call[]) {
  await waitFor(() =>
    expect(
      calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/connections'),
    ).toHaveLength(2),
  );
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

describe('ConnectionsScreen Strava', () => {
  beforeEach(() => jest.clearAllMocks());

  it('hides Strava when it is not available', async () => {
    await renderScreen({ strava_available: false, strava: false });
    await screen.findByText('Oura');
    expect(screen.queryByLabelText('Connect with Strava')).toBeNull();
    expect(screen.queryByText('Strava')).toBeNull();
  });

  it('connects Strava through the in-app browser', async () => {
    jest
      .mocked(WebBrowser.openAuthSessionAsync)
      .mockResolvedValue({ type: 'success', url: 'healthsync://strava/callback?code=c&state=s' });
    const calls = await renderScreen({ strava_available: true, strava: false });
    const connect = await screen.findByLabelText('Connect with Strava');
    await act(async () => {
      fireEvent.press(connect);
    });
    expect(await screen.findByText('Strava connected. Pulling your workouts.')).toBeTruthy();
    expect(WebBrowser.openAuthSessionAsync).toHaveBeenCalledWith(
      'https://strava.example.invalid/authorize',
      'healthsync://strava/callback',
    );
    const finish = calls.find((c) => c.path === '/api/v1/connections/strava/finish');
    expect(finish?.method).toBe('POST');
    expect(finish?.body).toEqual({ code: 'c', state: 's' });
    await settled(calls);
  });

  it('disconnects Strava after asking', async () => {
    const calls = await renderScreen({ strava_available: true, strava: true });
    const disconnect = await screen.findByText('Disconnect');
    await act(async () => {
      fireEvent.press(disconnect);
    });
    await waitFor(() =>
      expect(
        calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/connections/strava'),
      ).toBe(true),
    );
    expect(confirmAction).toHaveBeenCalledWith(
      'Disconnect Strava?',
      'Its workouts are removed from healthsync.',
      'Disconnect',
    );
    await settled(calls);
  });

  it('does not disconnect when the question is declined', async () => {
    jest.mocked(confirmAction).mockResolvedValueOnce(false);
    const calls = await renderScreen({ strava_available: true, strava: true });
    const disconnect = await screen.findByText('Disconnect');
    await act(async () => {
      fireEvent.press(disconnect);
    });
    await waitFor(() => expect(confirmAction).toHaveBeenCalled());
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
  });

  it('shows Powered by Strava with the card', async () => {
    await renderScreen({ strava_available: true, strava: true });
    expect(await screen.findByLabelText('Powered by Strava')).toBeTruthy();
    expect(screen.queryByLabelText('Connect with Strava')).toBeNull();
  });

  it('keeps a connected card with only Disconnect when Strava is not available', async () => {
    await renderScreen({ strava_available: false, strava: true });
    expect(await screen.findByLabelText('Powered by Strava')).toBeTruthy();
    expect(screen.getByText('Disconnect')).toBeTruthy();
    expect(screen.queryByLabelText('Connect with Strava')).toBeNull();
  });
});

describe('stravaParams', () => {
  it('reads code and state', () => {
    expect(stravaParams('healthsync://strava/callback?code=abc&state=xyz')).toEqual({
      code: 'abc',
      state: 'xyz',
    });
  });
  it('returns null for other URLs', () => {
    expect(stravaParams('healthsync://strava/callback?error=access_denied')).toBeNull();
    expect(stravaParams('healthsync://strava/callback?code=abc')).toBeNull();
  });
});

describe('ConnectionsScreen FreeStyle Libre', () => {
  beforeEach(() => jest.clearAllMocks());

  it('shows the LibreLinkUp guide and connects with email and password', async () => {
    const calls = await renderScreen({ strava_available: false, strava: false });
    expect(await screen.findByText('1. Install LibreLinkUp from the App Store.')).toBeTruthy();
    expect(screen.getByText('The LibreLinkUp account must follow only you.')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('LibreLinkUp email'), ' person@example.com ');
    await fireEvent.changeText(screen.getByLabelText('LibreLinkUp password'), 'made-up-pw');
    await act(async () => {
      fireEvent.press(screen.getByText('Connect FreeStyle Libre'));
    });
    expect(await screen.findByText('Libre connected.')).toBeTruthy();
    expect(calls).toContainEqual({
      method: 'POST',
      path: '/api/v1/connections/libre/start',
      body: { email: 'person@example.com', password: 'made-up-pw' },
    });
    await settled(calls);
  });

  it('shows the refusal and clears the password', async () => {
    const calls = await renderScreen({ strava_available: false, strava: false });
    await screen.findByText('1. Install LibreLinkUp from the App Store.');
    await fireEvent.changeText(screen.getByLabelText('LibreLinkUp email'), 'person@example.com');
    await fireEvent.changeText(screen.getByLabelText('LibreLinkUp password'), 'wrong');
    await act(async () => {
      fireEvent.press(screen.getByText('Connect FreeStyle Libre'));
    });
    expect(
      await screen.findByText('LibreLinkUp did not accept that email and password.'),
    ).toBeTruthy();
    expect(screen.getByLabelText('LibreLinkUp password').props.value).toBe('');
    expect(calls.filter((c) => c.path === '/api/v1/connections/libre/start')).toHaveLength(1);
  });

  it('shows the light and disconnects when connected', async () => {
    const calls = await renderScreen({ strava_available: false, strava: false, libre: true });
    expect(await screen.findByLabelText('FreeStyle Libre, Healthy')).toBeTruthy();
    expect(screen.queryByLabelText('LibreLinkUp password')).toBeNull();
    // Once connected, the steps fold away behind their heading.
    expect(screen.queryByText('1. Install LibreLinkUp from the App Store.')).toBeNull();
    await act(async () => {
      fireEvent.press(screen.getByText('How to set it up'));
    });
    expect(screen.getByText('1. Install LibreLinkUp from the App Store.')).toBeTruthy();
    await act(async () => {
      fireEvent.press(screen.getByText('Disconnect FreeStyle Libre'));
    });
    expect(await screen.findByText('Libre disconnected.')).toBeTruthy();
    expect(calls).toContainEqual({
      method: 'DELETE',
      path: '/api/v1/connections/libre',
      body: null,
    });
    await settled(calls);
  });
});
