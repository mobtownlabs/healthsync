import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient, SIGNED_OUT_MESSAGE } from '@/api/client';
import type { Me } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { PASSKEYS_RETURN_URL } from '@/config';
import { openPasskeysPage } from '@/lib/passkeys';
import PasskeysDone from '@/app/passkeys/done';
import ProfileScreen from '@/screens/ProfileScreen';

const mockRedirects: string[] = [];
jest.mock('expo-router', () => ({
  router: { push: jest.fn(), back: jest.fn() },
  Redirect: ({ href }: { href: string }) => {
    mockRedirects.push(href);
    return null;
  },
  useCanGoBack: () => false,
  Link: ({ children }: { children: unknown }) => children,
}));
jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));
jest.mock('@/components/TimezonePicker', () => ({ TimezonePicker: () => null }));

const LINK = 'https://health.test/passkeys/app?ticket=secret-ticket';
const open = jest.mocked(WebBrowser.openAuthSessionAsync);

const ME = {
  email: 'a@example.test',
  role: 'user',
  name: '',
  sex: '',
  birth_date: '',
  height_cm: 0,
  timezone: 'UTC',
  medications: '',
  drug_aliases: '',
  has_api_key: false,
} as unknown as Me;

type Reply = { status: number; body: unknown };

function makeApi(reply: () => Reply | Error) {
  const calls: string[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    calls.push(`${req.method} ${path}`);
    if (path === '/api/v1/me') {
      return new Response(JSON.stringify(ME), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (path !== '/api/v1/passkeys/session') {
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    const r = reply();
    if (r instanceof Error) throw r;
    return new Response(JSON.stringify(r.body), {
      status: r.status,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  return { api, session, calls };
}

const ok = (): Reply => ({ status: 200, body: { url: LINK, expires_in: 120 } });

function setOs(os: 'ios' | 'android' | 'web') {
  Object.defineProperty(Platform, 'OS', { configurable: true, get: () => os });
}

describe('openPasskeysPage', () => {
  afterEach(() => {
    jest.clearAllMocks();
    setOs('ios');
  });

  it('asks the server for a link and opens it in an ephemeral session on iPhone', async () => {
    setOs('ios');
    open.mockResolvedValue({ type: 'success', url: PASSKEYS_RETURN_URL });
    const { api, calls } = makeApi(ok);
    expect(await openPasskeysPage(api)).toBe('done');
    expect(calls).toEqual(['POST /api/v1/passkeys/session']);
    expect(open).toHaveBeenCalledWith(LINK, PASSKEYS_RETURN_URL, { preferEphemeralSession: true });
  });

  it('opens Android Custom Tabs the way sign-in does, with no ephemeral option', async () => {
    setOs('android');
    open.mockResolvedValue({ type: 'success', url: PASSKEYS_RETURN_URL });
    const { api } = makeApi(ok);
    await openPasskeysPage(api);
    expect(open).toHaveBeenCalledWith(LINK, PASSKEYS_RETURN_URL, undefined);
  });

  it('returns closed when the sheet is dismissed or cancelled', async () => {
    const { api } = makeApi(ok);
    open.mockResolvedValue({ type: 'dismiss' } as never);
    expect(await openPasskeysPage(api)).toBe('closed');
    open.mockResolvedValue({ type: 'cancel' } as never);
    expect(await openPasskeysPage(api)).toBe('closed');
  });

  it('asks again each time, never reusing a link', async () => {
    open.mockResolvedValue({ type: 'cancel' } as never);
    const { api, calls } = makeApi(ok);
    await openPasskeysPage(api);
    await openPasskeysPage(api);
    expect(calls).toHaveLength(2);
  });

  it('throws the server error and opens nothing', async () => {
    const { api } = makeApi(() => ({
      status: 500,
      body: { error: { code: 'x', message: 'The server had a problem.' } },
    }));
    await expect(openPasskeysPage(api)).rejects.toThrow('The server had a problem.');
    expect(open).not.toHaveBeenCalled();
  });
});

async function renderProfile(reply: () => Reply | Error) {
  const { api, session, calls } = makeApi(reply);
  await session.signedIn({ access_token: 'a1' });
  const refresh = jest.spyOn(session, 'refresh').mockResolvedValue('rejected');
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <ProfileScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  return { calls, refresh };
}

describe('Profile Passkeys row', () => {
  beforeEach(() => setOs('ios'));
  afterEach(() => {
    jest.clearAllMocks();
    setOs('ios');
  });

  it('shows the card and opens the page when Manage passkeys is pressed', async () => {
    open.mockResolvedValue({ type: 'success', url: PASSKEYS_RETURN_URL });
    await renderProfile(ok);
    expect(await screen.findByText('Sign-in')).toBeTruthy();
    expect(
      screen.getByText(
        'Sign in with Face ID, a fingerprint or your device PIN instead of a password. Passkeys are managed in a secure browser page.',
      ),
    ).toBeTruthy();
    await act(async () => {
      fireEvent.press(screen.getByText('Manage passkeys'));
    });
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('says so plainly when the request fails, and opens nothing', async () => {
    await renderProfile(() => new Error('network'));
    await act(async () => {
      fireEvent.press(await screen.findByText('Manage passkeys'));
    });
    expect(
      await screen.findByText(
        'Could not reach the healthsync server. Check your connection and try again.',
      ),
    ).toBeTruthy();
    expect(open).not.toHaveBeenCalled();
  });

  it('ends the session on 401 and opens nothing', async () => {
    const { refresh } = await renderProfile(() => ({ status: 401, body: {} }));
    await act(async () => {
      fireEvent.press(await screen.findByText('Manage passkeys'));
    });
    expect(await screen.findByText(SIGNED_OUT_MESSAGE)).toBeTruthy();
    expect(refresh).toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
  });

  it('returns to Profile quietly when the sheet is cancelled', async () => {
    open.mockResolvedValue({ type: 'cancel' } as never);
    await renderProfile(ok);
    await act(async () => {
      fireEvent.press(await screen.findByText('Manage passkeys'));
    });
    expect(screen.queryByText(/cancel/i)).toBeNull();
    expect(screen.queryByText(/could not/i)).toBeNull();
    expect(screen.getByText('Manage passkeys')).toBeTruthy();
  });

  it('is hidden on the web build', async () => {
    setOs('web');
    await renderProfile(ok);
    await screen.findByText('Change password');
    expect(screen.queryByText('Manage passkeys')).toBeNull();
  });
});

describe('healthsync://passkeys/done', () => {
  it('lands on Profile when there is nothing to go back to', async () => {
    mockRedirects.length = 0;
    const { api, session } = makeApi(ok);
    await render(
      <AuthProvider session={session} api={api}>
        <PasskeysDone />
      </AuthProvider>,
    );
    expect(new Set(mockRedirects)).toEqual(new Set(['/profile']));
  });
});
