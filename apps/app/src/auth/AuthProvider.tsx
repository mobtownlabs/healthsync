import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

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
  /** Whether GET /api/v1/me has answered, or failed, since this sign-in. */
  meLoaded: boolean;
  reloadMe: () => Promise<void>;
  /** Records locally that setup is done, once the server has it, even if GET /me then fails. */
  noteSetupDone: () => void;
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
  const [meLoaded, setMeLoaded] = useState(false);
  // Counts session changes, so an answer from GET /me for an earlier session is dropped.
  const generation = useRef(0);

  useEffect(() => {
    const unsubscribe = session.subscribe((next) => {
      generation.current += 1;
      setState(next);
      if (next !== 'signedIn') {
        // The next sign-in may be another account, so it starts over.
        setMe(null);
        setMeLoaded(false);
      }
    });
    if (session.getState() === 'loading') {
      void session.init();
    }
    return unsubscribe;
  }, [session]);

  // A 401 has already signed the person out. Other failures keep the last value.
  const fetchMe = useCallback(() => {
    const asked = generation.current;
    const current = () => generation.current === asked;
    return unwrap(api.GET('/api/v1/me'))
      .then(
        (next) => {
          if (current()) setMe(next);
        },
        () => undefined,
      )
      .finally(() => {
        if (current()) setMeLoaded(true);
      });
  }, [api]);
  const reloadMe = useCallback(async () => {
    await fetchMe();
  }, [fetchMe]);
  const noteSetupDone = useCallback(() => {
    setMe((m) => (m && !m.setup_done ? { ...m, setup_done: true } : m));
  }, []);

  useEffect(() => {
    if (state === 'signedIn') void fetchMe();
  }, [state, fetchMe]);

  // Never show the last account after signing out.
  const currentMe = state === 'signedIn' ? me : null;
  const currentMeLoaded = state === 'signedIn' && meLoaded;

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      session,
      api,
      me: currentMe,
      meLoaded: currentMeLoaded,
      reloadMe,
      noteSetupDone,
      signIn: () => runSignIn(session),
      signOut: () => session.signOut(),
    }),
    [state, session, api, currentMe, currentMeLoaded, reloadMe, noteSetupDone],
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
