import { createApiClient, type ApiClient } from '@/api/client';
import { apiBaseUrl } from '@/config';

import { persistentBackend } from './backend';
import { Session } from './session';
import { TokenStore } from './tokenStore';

let session: Session | null = null;
let api: ApiClient | null = null;

/**
 * The app's one session. The screens (through AuthProvider) and the background sync share it, so
 * a refresh token, which rotates, is never spent twice by two copies of the session.
 */
export function appSession(): Session {
  if (!session) session = new Session(new TokenStore(persistentBackend()), apiBaseUrl());
  return session;
}

/** The API client for the app's session. */
export function appApiClient(): ApiClient {
  if (!api) api = createApiClient(apiBaseUrl(), appSession());
  return api;
}
