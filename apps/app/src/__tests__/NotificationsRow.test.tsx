import { fireEvent, render, screen } from '@testing-library/react-native';
import { Linking } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import MoreScreen from '@/screens/MoreScreen';

jest.mock('expo-router', () => {
  const { Text } = jest.requireActual('react-native');
  return {
    Link: ({ children }: { children: React.ReactNode }) => <Text>{children}</Text>,
    router: { push: jest.fn() },
  };
});

const mockPermission = { current: { granted: false, status: 'denied', canAskAgain: false } };

jest.mock('expo-notifications', () => ({
  getPermissionsAsync: jest.fn(async () => mockPermission.current),
  requestPermissionsAsync: jest.fn(),
  setNotificationChannelAsync: jest.fn(),
  AndroidImportance: { HIGH: 6 },
  IosAuthorizationStatus: { PROVISIONAL: 3 },
  SchedulableTriggerInputTypes: { DATE: 'date' },
}));

async function renderMore() {
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const api = createApiClient(
    'http://test.invalid',
    session,
    async () =>
      new Response(JSON.stringify({ name: 'Sam Example', role: 'member', is_admin: false }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
  );
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <MoreScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
}

describe('Notifications in More', () => {
  it('shows notifications are off, with a way to the system settings', async () => {
    const open = jest.spyOn(Linking, 'openSettings').mockResolvedValue(undefined);
    await renderMore();
    expect(await screen.findByText('Notifications are off for healthsync')).toBeTruthy();
    await fireEvent.press(screen.getByText('Open settings'));
    expect(open).toHaveBeenCalled();
  });

  it('shows reminders are on', async () => {
    mockPermission.current = { granted: true, status: 'granted', canAskAgain: true };
    await renderMore();
    expect(await screen.findByText('Reminders are on')).toBeTruthy();
  });
});

describe('the web build', () => {
  it('says reminders are not available and never schedules', async () => {
    const web = jest.requireActual('@/notifications/notifier.web');
    expect(web.available).toBe(false);
    expect(await web.getPermission()).toBe('unavailable');
    expect(await web.requestPermission()).toBe('unavailable');
    expect(await web.scheduledIds()).toEqual([]);
  });
});
