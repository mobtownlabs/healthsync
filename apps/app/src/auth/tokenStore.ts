/** The signed-in session's tokens, kept in memory and in a persistent backend. */

export type Tokens = {
  accessToken: string;
  refreshToken: string | null;
  /** Milliseconds since the epoch, or null when the server did not say. */
  expiresAt: number | null;
};

/** A small async key-value store. Native uses the keychain or keystore, web uses sessionStorage. */
export interface KeyValueBackend {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
  removeItem(key: string): Promise<void>;
}

export const TOKENS_KEY = 'healthsync.tokens';

function parse(raw: string | null): Tokens | null {
  if (!raw) return null;
  try {
    const t = JSON.parse(raw) as Partial<Tokens>;
    if (typeof t.accessToken !== 'string' || !t.accessToken) return null;
    return {
      accessToken: t.accessToken,
      refreshToken: typeof t.refreshToken === 'string' ? t.refreshToken : null,
      expiresAt: typeof t.expiresAt === 'number' ? t.expiresAt : null,
    };
  } catch {
    return null;
  }
}

export class TokenStore {
  private tokens: Tokens | null = null;
  private loaded = false;

  constructor(private readonly backend: KeyValueBackend) {}

  /** The tokens in memory, without touching the backend. */
  current(): Tokens | null {
    return this.tokens;
  }

  async load(): Promise<Tokens | null> {
    if (!this.loaded) {
      try {
        this.tokens = parse(await this.backend.getItem(TOKENS_KEY));
      } catch {
        this.tokens = null;
      }
      this.loaded = true;
    }
    return this.tokens;
  }

  /** Refresh tokens rotate, so every new pair is saved before it is used. */
  async save(tokens: Tokens): Promise<void> {
    this.tokens = tokens;
    this.loaded = true;
    await this.backend.setItem(TOKENS_KEY, JSON.stringify(tokens));
  }

  async clear(): Promise<void> {
    this.tokens = null;
    this.loaded = true;
    try {
      await this.backend.removeItem(TOKENS_KEY);
    } catch {
      // Nothing more to do. The memory copy is gone either way.
    }
  }
}

/** For tests and as a fallback when no persistent store is available. */
export function memoryBackend(): KeyValueBackend & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    async getItem(key) {
      return data.get(key) ?? null;
    },
    async setItem(key, value) {
      data.set(key, value);
    },
    async removeItem(key) {
      data.delete(key);
    },
  };
}
