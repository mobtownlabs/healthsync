import {
  ApiError,
  createApiClient,
  createAuthedFetch,
  OFFLINE_MESSAGE,
  SIGNED_OUT_MESSAGE,
  toApiError,
  unwrap,
} from '@/api/client';
import type { RefreshResult } from '@/auth/session';

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function fakeSession(opts: { token?: string | null; refresh?: RefreshResult } = {}) {
  let token = opts.token === undefined ? 'old' : opts.token;
  return {
    accessToken: jest.fn(async () => token),
    refresh: jest.fn(async () => {
      if ((opts.refresh ?? 'refreshed') === 'refreshed') token = 'new';
      return opts.refresh ?? 'refreshed';
    }),
    expire: jest.fn(async () => undefined),
  };
}

const auth = (r: Request) => r.headers.get('Authorization');

describe('createAuthedFetch', () => {
  it('sends the bearer token', async () => {
    const base = jest.fn(async (_r: Request) => json({ ok: true }));
    const session = fakeSession();
    const res = await createAuthedFetch(session, base)(new Request('http://x.invalid/a'));
    expect(res.status).toBe(200);
    expect(auth(base.mock.calls[0]![0])).toBe('Bearer old');
    expect(session.refresh).not.toHaveBeenCalled();
  });

  it('on 401 refreshes once and retries with the new token, body included', async () => {
    const base = jest
      .fn<Promise<Response>, [Request]>()
      .mockResolvedValueOnce(json({ error: { code: 'unauthorized', message: 'x' } }, 401))
      .mockResolvedValueOnce(json({ ok: true }));
    const session = fakeSession();
    const req = new Request('http://x.invalid/doses', {
      method: 'POST',
      body: JSON.stringify({ drug: 'examplamide' }),
      headers: { 'Content-Type': 'application/json' },
    });
    const res = await createAuthedFetch(session, base)(req);
    expect(res.status).toBe(200);
    expect(session.refresh).toHaveBeenCalledTimes(1);
    const retry = base.mock.calls[1]![0];
    expect(auth(retry)).toBe('Bearer new');
    expect(await retry.text()).toBe(JSON.stringify({ drug: 'examplamide' }));
    expect(session.expire).not.toHaveBeenCalled();
  });

  it('signs out when the retry is refused too', async () => {
    const base = jest.fn(async (_r: Request) => json({}, 401));
    const session = fakeSession();
    const res = await createAuthedFetch(session, base)(new Request('http://x.invalid/a'));
    expect(res.status).toBe(401);
    expect(base).toHaveBeenCalledTimes(2);
    expect(session.refresh).toHaveBeenCalledTimes(1);
    expect(session.expire).toHaveBeenCalledTimes(1);
  });

  it('does not retry when the refresh is refused', async () => {
    const base = jest.fn(async (_r: Request) => json({}, 401));
    const session = fakeSession({ refresh: 'rejected' });
    await createAuthedFetch(session, base)(new Request('http://x.invalid/a'));
    expect(base).toHaveBeenCalledTimes(1);
  });

  it('keeps the session when the refresh cannot reach the server', async () => {
    const base = jest.fn(async (_r: Request) => json({}, 401));
    const session = fakeSession({ refresh: 'offline' });
    await createAuthedFetch(session, base)(new Request('http://x.invalid/a'));
    expect(base).toHaveBeenCalledTimes(1);
    expect(session.expire).not.toHaveBeenCalled();
  });

  it('signs out on 401 when there was no token at all', async () => {
    const base = jest.fn(async (_r: Request) => json({}, 401));
    const session = fakeSession({ token: null });
    await createAuthedFetch(session, base)(new Request('http://x.invalid/a'));
    expect(session.refresh).not.toHaveBeenCalled();
    expect(session.expire).toHaveBeenCalledTimes(1);
  });
});

describe('API errors', () => {
  it('uses the server message from {"error": {"code", "message"}}', () => {
    const err = toApiError(400, {
      error: { code: 'invalid_request', message: "sex: Input should be '', 'female' or 'male'" },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(400);
    expect(err.code).toBe('invalid_request');
    expect(err.message).toBe("sex: Input should be '', 'female' or 'male'");
  });

  it('falls back to a plain sentence when the body has no message', () => {
    expect(toApiError(401, null).message).toBe(SIGNED_OUT_MESSAGE);
    expect(toApiError(403, 'nope').code).toBe('http_403');
    expect(toApiError(502, undefined).message).toMatch(/server had a problem/);
  });

  it('unwrap throws the server error from a typed call', async () => {
    const api = createApiClient('http://x.invalid', fakeSession(), async () =>
      json({ error: { code: 'forbidden', message: 'Only owners can change roles.' } }, 403),
    );
    await expect(unwrap(api.GET('/api/v1/admin/users'))).rejects.toMatchObject({
      status: 403,
      code: 'forbidden',
      message: 'Only owners can change roles.',
    });
  });

  it('unwrap returns the data on success', async () => {
    const api = createApiClient('http://x.invalid', fakeSession(), async () =>
      json([
        { ts: '2026-12-01T08:00', drug: 'examplamide', dose_mg: 5, note: null, source: 'app' },
      ]),
    );
    const doses = await unwrap(api.GET('/api/v1/doses'));
    expect(doses[0]?.drug).toBe('examplamide');
  });

  it('unwrap turns a network failure into the offline message', async () => {
    const api = createApiClient('http://x.invalid', fakeSession(), async () => {
      throw new TypeError('Network request failed');
    });
    await expect(unwrap(api.GET('/api/v1/me'))).rejects.toMatchObject({
      code: 'offline',
      message: OFFLINE_MESSAGE,
    });
  });
});
