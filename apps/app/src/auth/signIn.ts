import { AuthRequest, CodeChallengeMethod, makeRedirectUri, ResponseType } from 'expo-auth-session';

import type { Session, TokenResponseBody } from './session';

export type SignInResult = { ok: true } | { ok: false; cancelled: boolean; message: string };

/** create opens the tab on the form to create an account (prompt=create), then signs in as usual. */
export type SignInOptions = { create?: boolean };

/**
 * Where the server sends the browser back. A development or store build gets
 * healthsync://auth/callback, Expo Go gets an exp:// address (allow `exp://` on a development
 * server), and the web build gets {origin}/auth/callback.
 */
export function signInRedirectUri(): string {
  return makeRedirectUri({ scheme: 'healthsync', path: 'auth/callback' });
}

/** OAuth 2.1 authorization code with PKCE (S256), as the public client the server names. */
export async function signIn(session: Session, options: SignInOptions = {}): Promise<SignInResult> {
  let config;
  try {
    config = await session.authConfig();
  } catch {
    return {
      ok: false,
      cancelled: false,
      message: 'Could not reach the healthsync server. Check your connection and try again.',
    };
  }
  const redirectUri = signInRedirectUri();
  const request = new AuthRequest({
    clientId: config.client_id,
    redirectUri,
    responseType: ResponseType.Code,
    scopes: config.scope.split(' ').filter(Boolean),
    usePKCE: true,
    codeChallengeMethod: CodeChallengeMethod.S256,
    extraParams: {
      resource: config.resource,
      ...(options.create ? { prompt: 'create' } : {}),
    },
  });
  const result = await request.promptAsync({
    authorizationEndpoint: config.authorization_endpoint,
  });
  if (result.type !== 'success') {
    const cancelled = result.type === 'cancel' || result.type === 'dismiss';
    const message =
      result.type === 'error'
        ? (result.error?.description ?? result.params.error_description ?? 'Sign-in failed.')
        : 'Sign-in was cancelled.';
    return { ok: false, cancelled, message };
  }
  const code = result.params.code;
  if (!code || !request.codeVerifier) {
    return { ok: false, cancelled: false, message: 'The server did not return a sign-in code.' };
  }
  const body = new URLSearchParams({
    grant_type: 'authorization_code',
    code,
    redirect_uri: redirectUri,
    client_id: config.client_id,
    code_verifier: request.codeVerifier,
    resource: config.resource,
  });
  try {
    const res = await fetch(config.token_endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        Accept: 'application/json',
      },
      body: body.toString(),
    });
    const json = (await res.json()) as TokenResponseBody & { error_description?: string };
    if (!res.ok || !json.access_token) {
      return {
        ok: false,
        cancelled: false,
        message: json.error_description ?? 'The server refused the sign-in. Try again.',
      };
    }
    await session.signedIn(json);
    return { ok: true };
  } catch {
    return {
      ok: false,
      cancelled: false,
      message: 'Could not finish signing in. Check your connection and try again.',
    };
  }
}
