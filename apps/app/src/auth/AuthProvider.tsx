import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

import { createApiClient, unwrap, type ApiClient } from '@/api/client';
import type { Me } from '@/api/types';
import { apiBaseUrl } from '@/config';

import { appApiClient, appSession } from './appSession';
import { Session, type SessionState } from './session';
import { signIn as runSignIn, type SignInResult } from './signIn';

type AuthContextValue = {
  state: SessionState;
  session: Session;
  api: ApiClient;
  /** The signed-in account from GET /api/v1/me, or null while it loads or when signed out. */
  me: Me | null;
  reloadMe: () => Promise<void>;
  signIn: () => Promise<SignInResult>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

/** The app's shared session (see appSession.ts). */
export function createSession(): Session {
  return appSession();
}

export function AuthProvider({
  children,
  session: given,
  api: givenApi,
}: {
  children: React.ReactNode;
  /** Tests pass their own session and client. */
  session?: Session;
  api?: ApiClient;
}) {
  const [session] = useState(() => given ?? createSession());
  const [api] = useState(
    () => givenApi ?? (given ? createApiClient(apiBaseUrl(), session) : appApiClient()),
  );
  const [state, setState] = useState<SessionState>(session.getState());
  const [me, setMe] = useState<Me | null>(null);

  useEffect(() => {
    const unsubscribe = session.subscribe(setState);
    if (session.getState() === 'loading') {
      void session.init();
    }
    return unsubscribe;
  }, [session]);

  // A 401 has already signed the person out. Other failures keep the last value.
  const fetchMe = useCallback(
    () => unwrap(api.GET('/api/v1/me')).then(setMe, () => undefined),
    [api],
  );
  const reloadMe = useCallback(async () => {
    await fetchMe();
  }, [fetchMe]);

  useEffect(() => {
    if (state === 'signedIn') void fetchMe();
  }, [state, fetchMe]);

  // Never show the last account after signing out.
  const currentMe = state === 'signedIn' ? me : null;

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      session,
      api,
      me: currentMe,
      reloadMe,
      signIn: () => runSignIn(session),
      signOut: () => session.signOut(),
    }),
    [state, session, api, currentMe, reloadMe],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}

export function useApiClient(): ApiClient {
  return useAuth().api;
}
