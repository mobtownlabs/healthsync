import { act, screen } from '@testing-library/react-native';
import { router, Slot, useLocalSearchParams } from 'expo-router';
import { renderRouter } from 'expo-router/testing-library';
import { Text } from 'react-native';

import RootLayout from '@/app/_layout';
import OuraCallback from '@/app/oura/callback';
import StravaCallback from '@/app/strava/callback';

function SetupStub() {
  const { step } = useLocalSearchParams<{ step?: string }>();
  return <Text>{step ? `Setup at ${step}` : 'Setup'}</Text>;
}

type Auth = {
  state: 'loading' | 'signedIn' | 'signedOut';
  me: { setup_done: boolean } | null;
  meLoaded: boolean;
  setupWanted?: boolean;
};

const auth: Auth = { state: 'signedIn', me: null, meLoaded: false, setupWanted: false };

jest.mock('@/auth/AuthProvider', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => children,
  useAuth: () => auth,
}));
jest.mock('@/health/hooks', () => ({ useHealthConnectAutoSync: () => undefined }));
jest.mock('@/health/task', () => ({}));
jest.mock('expo-splash-screen', () => ({
  preventAutoHideAsync: jest.fn(async () => undefined),
  hideAsync: jest.fn(async () => undefined),
}));
jest.mock('expo-web-browser', () => ({ maybeCompleteAuthSession: jest.fn() }));

function routes() {
  return {
    _layout: RootLayout,
    '(tabs)/_layout': () => <Slot />,
    '(tabs)/index': () => <Text>Home</Text>,
    '(tabs)/more': () => <Text>More</Text>,
    '(tabs)/connections': () => <Text>Connections</Text>,
    setup: SetupStub,
    'legal/[doc]': () => <Text>Legal</Text>,
    'health-connect/privacy': () => <Text>Privacy</Text>,
    'auth/callback': () => <Text>Signing in</Text>,
    'oura/callback': OuraCallback,
    'strava/callback': StravaCallback,
    'setup-upload': () => <Text>Upload</Text>,
    welcome: () => <Text>Welcome</Text>,
  };
}

function set(next: Partial<Auth>) {
  Object.assign(auth, next);
}

describe('the setup gate in the root layout', () => {
  beforeEach(() => set({ state: 'signedIn', me: null, meLoaded: false, setupWanted: false }));

  it('a sign-in with a step still missing opens setup, even for an account that finished it', async () => {
    set({ me: { setup_done: true }, meLoaded: true, setupWanted: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/' });
    });
    expect(screen.getByText('Setup')).toBeTruthy();
    expect(screen.queryByText('Home')).toBeNull();
  });

  it('existing account goes straight Home', async () => {
    set({ me: { setup_done: true }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/' });
    });
    expect(screen.getByText('Home')).toBeTruthy();
    expect(screen.queryByText('Setup')).toBeNull();
  });

  it('new account opens setup', async () => {
    set({ me: { setup_done: false }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/' });
    });
    expect(screen.getByText('Setup')).toBeTruthy();
    expect(screen.queryByText('Home')).toBeNull();
  });

  it('shows nothing while the account loads, so Home never flashes', async () => {
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/' });
    });
    expect(screen.queryByText('Home')).toBeNull();
    expect(screen.queryByText('Setup')).toBeNull();
  });

  it('goes Home when the account cannot be read', async () => {
    set({ me: null, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/' });
    });
    expect(screen.getByText('Home')).toBeTruthy();
  });

  it('setup stays open after it is done, so More can run it again', async () => {
    set({ me: { setup_done: true }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/setup' });
    });
    // The gate sends only unfinished accounts to setup and never sends finished ones away from it.
    expect(screen.getByText('Setup')).toBeTruthy();
    expect(screen).toHavePathname('/setup');
    expect(screen.queryByText('Home')).toBeNull();
  });

  it('signed out people see the welcome page, not setup', async () => {
    set({ state: 'signedOut', me: null, meLoaded: false });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/setup' });
    });
    expect(screen.getByText('Welcome')).toBeTruthy();
  });

  it.each(['oura', 'strava'])(
    'the %s callback returns to the source step during first-run setup',
    async (source) => {
      set({ me: { setup_done: false }, meLoaded: true });
      await act(async () => {
        renderRouter(routes(), { initialUrl: `/${source}/callback` });
      });
      expect(await screen.findByText('Setup at source')).toBeTruthy();
    },
  );

  it.each(['oura', 'strava'])('the %s callback goes to Connections otherwise', async (source) => {
    set({ me: { setup_done: true }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: `/${source}/callback` });
    });
    expect(await screen.findByText('Connections')).toBeTruthy();
  });

  it('a callback opened over setup goes back to where the person was', async () => {
    set({ me: { setup_done: true }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/setup?step=claude' });
    });
    expect(screen.getByText('Setup at claude')).toBeTruthy();
    await act(async () => {
      router.push('/oura/callback');
    });
    expect(await screen.findByText('Setup at claude')).toBeTruthy();
    expect(screen.queryByText('Connections')).toBeNull();
  });
});
