import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';

const BASE = 'http://test.invalid';
const CONFIG = {
  client_id: 'healthsync-app',
  authorization_endpoint: `${BASE}/authorize`,
  token_endpoint: `${BASE}/token`,
  revocation_endpoint: `${BASE}/revoke`,
  scope: 'health',
  resource: `${BASE}/api/v1`,
  code_challenge_method: 'S256',
  redirect_uris: ['healthsync://auth/callback'],
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

type Call = { url: string; init?: RequestInit };

function setup(tokenReply: () => Response | Promise<Response>, now = 1_000_000) {
  const calls: Call[] = [];
  const fetchFn = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.endsWith('/api/v1/auth/config')) return json(CONFIG);
    if (url.endsWith('/token')) return tokenReply();
    if (url.endsWith('/api/v1/auth/revoke')) return json({ message: 'Signed out.' });
    return json({}, 404);
  });
  const store = new TokenStore(memoryBackend());
  const session = new Session(store, BASE, fetchFn, () => now);
  return { session, store, calls, fetchFn };
}

describe('Session', () => {
  it('starts signed out without tokens and signed in with them', async () => {
    const { session, store } = setup(() => json({}));
    expect(await session.init()).toBe('signedOut');
    await store.save({ accessToken: 'a', refreshToken: 'r', expiresAt: null });
    const again = new Session(store, BASE);
    expect(await again.init()).toBe('signedIn');
  });

  it('refreshes with the refresh token and saves the rotated pair', async () => {
    const { session, store, calls } = setup(() =>
      json({ access_token: 'a2', refresh_token: 'r2', expires_in: 3600 }),
    );
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1', expires_in: 3600 });

    expect(await session.refresh()).toBe('refreshed');
    expect(store.current()).toEqual({
      accessToken: 'a2',
      refreshToken: 'r2',
      expiresAt: 1_000_000 + 3_600_000,
    });
    const tokenCall = calls.find((c) => c.url.endsWith('/token'))!;
    const body = new URLSearchParams(String(tokenCall.init?.body));
    expect(body.get('grant_type')).toBe('refresh_token');
    expect(body.get('refresh_token')).toBe('r1');
    expect(body.get('client_id')).toBe('healthsync-app');
    expect(body.get('resource')).toBe(`${BASE}/api/v1`);
  });

  it('runs one refresh for concurrent callers, since refresh tokens rotate', async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const { session, calls } = setup(async () => {
      await gate;
      return json({ access_token: 'a2', refresh_token: 'r2' });
    });
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1' });
    const both = Promise.all([session.refresh(), session.refresh()]);
    release();
    expect(await both).toEqual(['refreshed', 'refreshed']);
    expect(calls.filter((c) => c.url.endsWith('/token'))).toHaveLength(1);
  });

  it('ends the session when the server refuses the refresh token', async () => {
    const { session, store } = setup(() => json({ error: 'invalid_grant' }, 400));
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1' });
    const heard: string[] = [];
    session.subscribe((s) => heard.push(s));

    expect(await session.refresh()).toBe('rejected');
    expect(store.current()).toBeNull();
    expect(session.getState()).toBe('signedOut');
    expect(heard).toEqual(['signedOut']);
  });

  it('keeps the session when the server cannot be reached', async () => {
    const { session, store } = setup(() => {
      throw new TypeError('Network request failed');
    });
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1' });
    expect(await session.refresh()).toBe('offline');
    expect(store.current()?.accessToken).toBe('a1');
    expect(session.getState()).toBe('signedIn');
  });

  it('refreshes before handing out a token that is about to expire', async () => {
    const { session } = setup(() => json({ access_token: 'a2', refresh_token: 'r2' }));
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1', expires_in: 10 });
    expect(await session.accessToken()).toBe('a2');
  });

  it('signs out by revoking on the server, then forgetting the tokens', async () => {
    const { session, store, calls } = setup(() => json({}));
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1' });
    await session.signOut();
    const revoke = calls.find((c) => c.url.endsWith('/api/v1/auth/revoke'))!;
    expect(revoke.init?.method).toBe('POST');
    expect((revoke.init?.headers as Record<string, string>).Authorization).toBe('Bearer a1');
    expect(store.current()).toBeNull();
    expect(session.getState()).toBe('signedOut');
  });

  it('still signs out locally when the revoke call fails', async () => {
    const { session, store, fetchFn } = setup(() => json({}));
    await session.signedIn({ access_token: 'a1', refresh_token: 'r1' });
    fetchFn.mockRejectedValueOnce(new TypeError('offline'));
    await session.signOut();
    expect(store.current()).toBeNull();
    expect(session.getState()).toBe('signedOut');
  });
});
