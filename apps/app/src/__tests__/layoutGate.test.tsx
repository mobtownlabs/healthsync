import { act, screen } from '@testing-library/react-native';
import { Slot } from 'expo-router';
import { renderRouter } from 'expo-router/testing-library';
import { Text } from 'react-native';

import RootLayout from '@/app/_layout';

type Auth = {
  state: 'loading' | 'signedIn' | 'signedOut';
  me: { setup_done: boolean } | null;
  meLoaded: boolean;
};

const auth: Auth = { state: 'signedIn', me: null, meLoaded: false };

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
    setup: () => <Text>Setup</Text>,
    'setup-upload': () => <Text>Upload</Text>,
    welcome: () => <Text>Welcome</Text>,
  };
}

function set(next: Partial<Auth>) {
  Object.assign(auth, next);
}

describe('the setup gate in the root layout', () => {
  beforeEach(() => set({ state: 'signedIn', me: null, meLoaded: false }));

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

  it('setup from More runs it again without changing done', async () => {
    set({ me: { setup_done: true }, meLoaded: true });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/setup' });
    });
    expect(screen.getByText('Setup')).toBeTruthy();
    expect(auth.me?.setup_done).toBe(true);
  });

  it('signed out people see the welcome page, not setup', async () => {
    set({ state: 'signedOut', me: null, meLoaded: false });
    await act(async () => {
      renderRouter(routes(), { initialUrl: '/setup' });
    });
    expect(screen.getByText('Welcome')).toBeTruthy();
  });
});
