import type { components } from '@/api/schema';

import type { Tokens, TokenStore } from './tokenStore';

export type AuthConfig = components['schemas']['AuthConfig'];

type Fetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

/** What the OAuth token endpoint returns (RFC 6749 section 5.1). */
export type TokenResponseBody = {
  access_token: string;
  refresh_token?: string;
  expires_in?: number;
  token_type?: string;
};

export type SessionState = 'loading' | 'signedOut' | 'signedIn';

/** refreshed: new tokens saved. rejected: the server refused, so the session ended. offline: no answer. */
export type RefreshResult = 'refreshed' | 'rejected' | 'offline';

/** Refresh a little early, so a token never expires in flight. */
const EXPIRY_MARGIN_MS = 30_000;

export function tokensFrom(body: TokenResponseBody, now = Date.now()): Tokens {
  return {
    accessToken: body.access_token,
    refreshToken: body.refresh_token ?? null,
    expiresAt: typeof body.expires_in === 'number' ? now + body.expires_in * 1000 : null,
  };
}

/**
 * The app's sign-in session: the tokens, the refresh step and sign-out.
 *
 * Refresh tokens rotate, so a refresh runs at most once at a time and its new tokens are saved
 * before anything uses them. When a refresh fails the session ends and listeners hear signedOut.
 */
export class Session {
  private state: SessionState = 'loading';
  private listeners = new Set<(state: SessionState) => void>();
  private refreshing: Promise<RefreshResult> | null = null;
  private config: AuthConfig | null = null;

  constructor(
    private readonly store: TokenStore,
    private readonly baseUrl: string,
    private readonly fetchFn: Fetch = (input, init) => fetch(input, init),
    private readonly now: () => number = Date.now,
  ) {}

  getState(): SessionState {
    return this.state;
  }

  subscribe(listener: (state: SessionState) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private setState(state: SessionState) {
    if (state === this.state) return;
    this.state = state;
    for (const listener of this.listeners) listener(state);
  }

  async init(): Promise<SessionState> {
    const tokens = await this.store.load();
    this.setState(tokens ? 'signedIn' : 'signedOut');
    return this.state;
  }

  /** GET /api/v1/auth/config, fetched once. It needs no token. */
  async authConfig(): Promise<AuthConfig> {
    if (this.config) return this.config;
    const res = await this.fetchFn(`${this.baseUrl}/api/v1/auth/config`, {
      headers: { Accept: 'application/json' },
    });
    if (!res.ok) throw new Error('The server did not return its sign-in settings.');
    this.config = (await res.json()) as AuthConfig;
    return this.config;
  }

  async signedIn(body: TokenResponseBody): Promise<void> {
    await this.store.save(tokensFrom(body, this.now()));
    this.setState('signedIn');
  }

  /** The access token to send, refreshed first when it is about to expire. */
  async accessToken(): Promise<string | null> {
    const tokens = this.store.current() ?? (await this.store.load());
    if (!tokens) return null;
    if (tokens.expiresAt !== null && tokens.refreshToken) {
      if (this.now() >= tokens.expiresAt - EXPIRY_MARGIN_MS) {
        const result = await this.refresh();
        if (result === 'rejected') return null;
        return this.store.current()?.accessToken ?? null;
      }
    }
    return tokens.accessToken;
  }

  /** Swap the refresh token for new tokens. Concurrent callers share one request. */
  refresh(): Promise<RefreshResult> {
    if (!this.refreshing) {
      this.refreshing = this.doRefresh().finally(() => {
        this.refreshing = null;
      });
    }
    return this.refreshing;
  }

  private async doRefresh(): Promise<RefreshResult> {
    const tokens = this.store.current() ?? (await this.store.load());
    if (!tokens?.refreshToken) {
      await this.expire();
      return 'rejected';
    }
    let config: AuthConfig;
    let res: Response;
    try {
      config = await this.authConfig();
      const body = new URLSearchParams({
        grant_type: 'refresh_token',
        refresh_token: tokens.refreshToken,
        client_id: config.client_id,
        resource: config.resource,
      });
      res = await this.fetchFn(config.token_endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          Accept: 'application/json',
        },
        body: body.toString(),
      });
    } catch {
      // A network failure is not a rejected token. Keep the session and let the caller report it.
      return 'offline';
    }
    if (res.status >= 500) return 'offline';
    let json: TokenResponseBody | null = null;
    if (res.ok) {
      try {
        json = (await res.json()) as TokenResponseBody;
      } catch {
        json = null;
      }
    }
    if (!json?.access_token) {
      await this.expire();
      return 'rejected';
    }
    // The old refresh token stops working now, so keep it only if the server sent no new one.
    await this.store.save({
      ...tokensFrom(json, this.now()),
      refreshToken: json.refresh_token ?? tokens.refreshToken,
    });
    return 'refreshed';
  }

  /** Forget the tokens without asking the server, for tokens it no longer accepts. */
  async expire(): Promise<void> {
    await this.store.clear();
    this.setState('signedOut');
  }

  /** Sign out: POST /api/v1/auth/revoke ends this session on the server, then forget the tokens. */
  async signOut(): Promise<void> {
    const tokens = this.store.current() ?? (await this.store.load());
    if (tokens) {
      try {
        await this.fetchFn(`${this.baseUrl}/api/v1/auth/revoke`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${tokens.accessToken}`, Accept: 'application/json' },
        });
      } catch {
        // Signed out locally regardless. The token expires within the hour.
      }
    }
    await this.expire();
  }
}
