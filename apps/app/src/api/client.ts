import createClient from 'openapi-fetch';

import type { Session } from '@/auth/session';

import type { paths } from './schema';

export type ApiClient = ReturnType<typeof createClient<paths>>;

/** An API failure with a sentence that can be shown to the person as it is. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export const OFFLINE_MESSAGE =
  'Could not reach the healthsync server. Check your connection and try again.';
export const SIGNED_OUT_MESSAGE = 'Your session has ended. Sign in again.';

function genericMessage(status: number): string {
  if (status === 401) return SIGNED_OUT_MESSAGE;
  if (status === 403) return 'Your account may not do this.';
  if (status === 404) return 'Not found.';
  if (status === 413) return 'That file is too large.';
  if (status >= 500) return 'The server had a problem. Try again in a minute.';
  return `The request failed (${status}).`;
}

/** Turn an error body of the shape {"error": {"code", "message"}} into an ApiError. */
export function toApiError(status: number, body: unknown): ApiError {
  const detail = (body as { error?: { code?: unknown; message?: unknown } } | null)?.error;
  const message =
    typeof detail?.message === 'string' && detail.message ? detail.message : genericMessage(status);
  const code = typeof detail?.code === 'string' ? detail.code : `http_${status}`;
  return new ApiError(message, status, code);
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** The data of an openapi-fetch result, or a thrown ApiError carrying the server's message. */
export async function unwrap<T>(promise: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await promise;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw new ApiError(OFFLINE_MESSAGE, 0, 'offline');
  }
  if (result.error !== undefined || !result.response.ok) {
    throw toApiError(result.response.status, result.error);
  }
  return result.data as T;
}

/**
 * fetch with the session's bearer token. On a 401 it refreshes once and retries; if the refresh
 * is refused or the retry still gets 401, the session ends and the person sees the welcome screen.
 */
export function createAuthedFetch(
  session: Pick<Session, 'accessToken' | 'refresh' | 'expire'>,
  baseFetch: (input: Request) => Promise<Response> = (input) => fetch(input),
) {
  const withToken = (request: Request, token: string | null) => {
    if (token) request.headers.set('Authorization', `Bearer ${token}`);
    return request;
  };
  return async (input: Request): Promise<Response> => {
    const spare = input.clone();
    const token = await session.accessToken();
    const first = await baseFetch(withToken(input, token));
    if (first.status !== 401) return first;
    if (!token) {
      await session.expire();
      return first;
    }
    const result = await session.refresh();
    if (result === 'offline') return first;
    if (result === 'rejected') return first; // refresh() has already ended the session
    const second = await baseFetch(withToken(spare, await session.accessToken()));
    if (second.status === 401) await session.expire();
    return second;
  };
}

export function createApiClient(
  baseUrl: string,
  session: Pick<Session, 'accessToken' | 'refresh' | 'expire'>,
  baseFetch?: (input: Request) => Promise<Response>,
): ApiClient {
  return createClient<paths>({
    baseUrl,
    fetch: createAuthedFetch(session, baseFetch),
    headers: { Accept: 'application/json' },
  });
}
