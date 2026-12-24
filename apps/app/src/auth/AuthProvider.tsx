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
import { phoneHealthMissing as defaultPhoneHealthMissing } from './setupCheck';
import { signIn as runSignIn, type SignInOptions, type SignInResult } from './signIn';

type AuthContextValue = {
  state: SessionState;
  session: Session;
  api: ApiClient;
  /** The signed-in account from GET /api/v1/me, or null while it loads or when signed out. */
  me: Me | null;
  /** Whether GET /api/v1/me has answered, or failed, since this sign-in. */
  meLoaded: boolean;
  reloadMe: () => Promise<void>;
  /**
   * Right after a sign-in, true when the walkthrough should open even though the account finished
   * it before: a step is missing, or this phone has not connected its health data.
   */
  setupWanted: boolean;
  /** Records locally that setup is done, once the server has it, even if GET /me then fails. */
  noteSetupDone: () => void;
  /** With create, the sign-in tab opens on the form to create an account. */
  signIn: (options?: SignInOptions) => Promise<SignInResult>;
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
  phoneHealthMissing,
}: {
  children: React.ReactNode;
  /** Tests pass their own session and client. */
  session?: Session;
  api?: ApiClient;
  /** Tests pass their own answer for this phone's health data. */
  phoneHealthMissing?: () => Promise<boolean>;
}) {
  const [session] = useState(() => given ?? createSession());
  const [api] = useState(
    () => givenApi ?? (given ? createApiClient(apiBaseUrl(), session) : appApiClient()),
  );
  const [state, setState] = useState<SessionState>(session.getState());
  const [me, setMe] = useState<Me | null>(null);
  const [meLoaded, setMeLoaded] = useState(false);
  // Set when a sign-in starts in this app, so the walkthrough check runs once it succeeds. Opening
  // the app already signed in never runs it.
  const [afterSignIn, setAfterSignIn] = useState(false);
  // null until the check has answered.
  const [setupWanted, setSetupWanted] = useState<boolean | null>(null);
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
        setSetupWanted(null);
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
    setAfterSignIn(false);
    setSetupWanted(false);
  }, []);

  useEffect(() => {
    if (state === 'signedIn') void fetchMe();
  }, [state, fetchMe]);

  // After a sign-in, ask whether this phone's health data is connected before Home shows.
  const checking = state === 'signedIn' && meLoaded && afterSignIn && setupWanted === null;
  useEffect(() => {
    if (!checking) return;
    const asked = generation.current;
    void (phoneHealthMissing ?? defaultPhoneHealthMissing)().then((wanted) => {
      if (generation.current === asked) setSetupWanted(wanted);
    });
  }, [checking, phoneHealthMissing]);

  const signIn = useCallback(
    async (options?: SignInOptions) => {
      setAfterSignIn(true);
      setSetupWanted(null);
      const result = await runSignIn(session, options);
      if (!result.ok) setAfterSignIn(false);
      return result;
    },
    [session],
  );

  // Never show the last account after signing out.
  const currentMe = state === 'signedIn' ? me : null;
  const currentMeLoaded = state === 'signedIn' && meLoaded && !checking;
  const currentSetupWanted = state === 'signedIn' && afterSignIn && setupWanted === true;

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      session,
      api,
      me: currentMe,
      meLoaded: currentMeLoaded,
      reloadMe,
      setupWanted: currentSetupWanted,
      noteSetupDone,
      signIn,
      signOut: () => session.signOut(),
    }),
    [
      state,
      session,
      api,
      currentMe,
      currentMeLoaded,
      currentSetupWanted,
      reloadMe,
      noteSetupDone,
      signIn,
    ],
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
