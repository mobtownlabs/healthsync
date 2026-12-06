import { memoryBackend, TOKENS_KEY, TokenStore } from '@/auth/tokenStore';

const tokens = { accessToken: 'access-1', refreshToken: 'refresh-1', expiresAt: 1000 };

describe('TokenStore', () => {
  it('saves to the backend and loads back', async () => {
    const backend = memoryBackend();
    await new TokenStore(backend).save(tokens);
    expect(JSON.parse(backend.data.get(TOKENS_KEY)!)).toEqual(tokens);

    const fresh = new TokenStore(backend);
    expect(fresh.current()).toBeNull();
    expect(await fresh.load()).toEqual(tokens);
    expect(fresh.current()).toEqual(tokens);
  });

  it('clears memory and the backend', async () => {
    const backend = memoryBackend();
    const store = new TokenStore(backend);
    await store.save(tokens);
    await store.clear();
    expect(store.current()).toBeNull();
    expect(backend.data.has(TOKENS_KEY)).toBe(false);
    expect(await store.load()).toBeNull();
  });

  it('treats unreadable or incomplete data as signed out', async () => {
    const backend = memoryBackend();
    backend.data.set(TOKENS_KEY, '{not json');
    expect(await new TokenStore(backend).load()).toBeNull();
    backend.data.set(TOKENS_KEY, JSON.stringify({ refreshToken: 'r' }));
    expect(await new TokenStore(backend).load()).toBeNull();
  });

  it('treats a failing backend as signed out', async () => {
    const backend = memoryBackend();
    backend.getItem = async () => {
      throw new Error('keychain locked');
    };
    expect(await new TokenStore(backend).load()).toBeNull();
  });

  it('fills in missing optional fields', async () => {
    const backend = memoryBackend();
    backend.data.set(TOKENS_KEY, JSON.stringify({ accessToken: 'a' }));
    expect(await new TokenStore(backend).load()).toEqual({
      accessToken: 'a',
      refreshToken: null,
      expiresAt: null,
    });
  });
});
