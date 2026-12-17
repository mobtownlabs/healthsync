import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';

import { getPermission } from '@/notifications/notifier';

jest.mock('expo-notifications', () => ({
  AndroidImportance: { HIGH: 4 },
  IosAuthorizationStatus: { PROVISIONAL: 3 },
  getPermissionsAsync: jest.fn(),
}));

const answer = (p: { granted: boolean; status: string; canAskAgain: boolean }) =>
  jest.mocked(Notifications.getPermissionsAsync).mockResolvedValueOnce(p as never);

describe('the notification permission', () => {
  const os = Platform.OS;
  afterEach(() => {
    Platform.OS = os;
  });

  it('can still be asked for on a new Android phone, where expo says denied before any question', async () => {
    Platform.OS = 'android';
    answer({ granted: false, status: 'denied', canAskAgain: true });
    expect(await getPermission()).toBe('undetermined');
  });

  it('is denied once Android will not ask again', async () => {
    Platform.OS = 'android';
    answer({ granted: false, status: 'denied', canAskAgain: false });
    expect(await getPermission()).toBe('denied');
  });

  it('is granted, undetermined or denied on an iPhone as expo says', async () => {
    Platform.OS = 'ios';
    answer({ granted: true, status: 'granted', canAskAgain: true });
    expect(await getPermission()).toBe('granted');
    answer({ granted: false, status: 'undetermined', canAskAgain: true });
    expect(await getPermission()).toBe('undetermined');
    answer({ granted: false, status: 'denied', canAskAgain: false });
    expect(await getPermission()).toBe('denied');
  });
});
