import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { Text } from 'react-native';

import { createApiClient } from '@/api/client';
import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';

jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));
// Signing in opens a browser tab; here it signs the session in at once.
jest.mock('@/auth/signIn', () => ({
  signIn: jest.fn(async (session: { signedIn: (t: { access_token: string }) => Promise<void> }) => {
    await session.signedIn({ access_token: 'fresh' });
    return { ok: true };
  }),
}));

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

function SetupProbe() {
  const { meLoaded, setupWanted, signIn, noteSetupDone } = useAuth();
  return (
    <>
      <Text>{`loaded ${String(meLoaded)} wanted ${String(setupWanted)}`}</Text>
      <Text onPress={() => void signIn({ create: true })}>sign in</Text>
      <Text onPress={noteSetupDone}>done</Text>
    </>
  );
}

function setupStatus(done: boolean[]) {
  return {
    done: true,
    card_hidden: false,
    items: done.map((d, i) => ({ key: `k${i}`, title: `Step ${i}`, done: d, link: `setup/k${i}` })),
  };
}

async function mountSignedOut(status: unknown, phoneMissing: boolean) {
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    if (path === '/api/v1/me') return reply(account('me@example.invalid'));
    if (path === '/api/v1/setup') return reply(status);
    return reply({});
  });
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  await session.init();
  const api = createApiClient('http://test.invalid', session, fetchFn);
  await render(
    <AuthProvider session={session} api={api} phoneHealthMissing={async () => phoneMissing}>
      <SetupProbe />
    </AuthProvider>,
  );
  return { fetchFn, session, api };
}

const setupCalls = (fetchFn: jest.Mock) =>
  fetchFn.mock.calls.filter(([req]) => new URL((req as Request).url).pathname === '/api/v1/setup');

describe('the walkthrough after a sign-in', () => {
  it('stays closed when only optional connections are missing', async () => {
    // An account that finished setup and connected only this phone's health data, as many will.
    await mountSignedOut(setupStatus([true, false, true, false]), false);
    await act(async () => {
      fireEvent.press(screen.getByText('sign in'));
    });
    expect(await screen.findByText('loaded true wanted false')).toBeTruthy();
  });

  it('opens when this phone has not connected its health data, until it is finished', async () => {
    await mountSignedOut(setupStatus([true, true, true, true]), true);
    await act(async () => {
      fireEvent.press(screen.getByText('sign in'));
    });
    expect(await screen.findByText('loaded true wanted true')).toBeTruthy();
    // Finishing or skipping ends it.
    await act(async () => {
      fireEvent.press(screen.getByText('done'));
    });
    expect(screen.getByText('loaded true wanted false')).toBeTruthy();
  });

  it('stays closed when every step is done', async () => {
    await mountSignedOut(setupStatus([true, true, true, true]), false);
    await act(async () => {
      fireEvent.press(screen.getByText('sign in'));
    });
    expect(await screen.findByText('loaded true wanted false')).toBeTruthy();
  });

  it('never asks when the app opens already signed in', async () => {
    const fetchFn = jest.fn(async (req: Request) =>
      new URL(req.url).pathname === '/api/v1/me'
        ? reply(account('me@example.invalid'))
        : reply(setupStatus([false])),
    );
    const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
    const api = createApiClient('http://test.invalid', session, fetchFn);
    await session.signedIn({ access_token: 'kept' });
    await render(
      <AuthProvider session={session} api={api} phoneHealthMissing={async () => true}>
        <SetupProbe />
      </AuthProvider>,
    );
    expect(await screen.findByText('loaded true wanted false')).toBeTruthy();
    expect(setupCalls(fetchFn)).toHaveLength(0);
  });
});
