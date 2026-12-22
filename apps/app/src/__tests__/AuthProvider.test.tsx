import { act, render, screen } from '@testing-library/react-native';
import { Text } from 'react-native';

import { createApiClient } from '@/api/client';
import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';

jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));

function account(email: string) {
  return {
    id: 1,
    email,
    name: 'Testy',
    role: 'member',
    is_admin: false,
    sex: '',
    birth_date: '',
    height_cm: 0,
    timezone: 'UTC',
    medications: '',
    drug_aliases: '',
    medication_list: [],
    age: null,
    has_api_key: false,
    terms_version: null,
    setup_done: true,
  };
}

function Probe() {
  const { me, meLoaded } = useAuth();
  return <Text>{`me ${me?.email ?? 'none'} loaded ${String(meLoaded)}`}</Text>;
}

const reply = (payload: unknown) =>
  new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });

describe('AuthProvider', () => {
  it('ignores an account that answers after signing out and in again', async () => {
    // The first GET /me is slow, the second is not.
    let releaseFirst: () => void = () => undefined;
    const first = new Promise<Response>((resolve) => {
      releaseFirst = () => resolve(reply(account('first@example.invalid')));
    });
    const answers = [first, Promise.resolve(reply(account('second@example.invalid')))];
    const fetchFn = jest.fn(async (req: Request) => {
      if (new URL(req.url).pathname === '/api/v1/me') return answers.shift() ?? reply({});
      return reply({});
    });
    const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
    const api = createApiClient('http://test.invalid', session, fetchFn);
    await session.signedIn({ access_token: 'a1' });

    await render(
      <AuthProvider session={session} api={api}>
        <Probe />
      </AuthProvider>,
    );
    expect(screen.getByText('me none loaded false')).toBeTruthy();

    await act(async () => {
      await session.expire();
    });
    await act(async () => {
      await session.signedIn({ access_token: 'a2' });
    });
    expect(await screen.findByText('me second@example.invalid loaded true')).toBeTruthy();

    // The first sign-in's answer arrives last. It belongs to a session that has ended.
    await act(async () => {
      releaseFirst();
      await first;
    });
    expect(screen.getByText('me second@example.invalid loaded true')).toBeTruthy();
  });

  it('ignores an account that answers after signing out', async () => {
    let release: () => void = () => undefined;
    const held = new Promise<Response>((resolve) => {
      release = () => resolve(reply(account('gone@example.invalid')));
    });
    const fetchFn = jest.fn(async () => held);
    const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
    const api = createApiClient('http://test.invalid', session, fetchFn);
    await session.signedIn({ access_token: 'a1' });

    await render(
      <AuthProvider session={session} api={api}>
        <Probe />
      </AuthProvider>,
    );
    await act(async () => {
      await session.expire();
      release();
      await held;
    });
    expect(screen.getByText('me none loaded false')).toBeTruthy();
    // Signing in again does not show the old account while the new one loads.
    jest.mocked(fetchFn).mockImplementation(async () => new Promise<Response>(() => undefined));
    await act(async () => {
      await session.signedIn({ access_token: 'a2' });
    });
    expect(screen.getByText('me none loaded false')).toBeTruthy();
  });
});
