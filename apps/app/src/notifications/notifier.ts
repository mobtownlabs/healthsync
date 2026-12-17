/**
 * Local notifications on iOS and Android through expo-notifications. Only scheduled, on-device
 * notifications are used: no push token is requested and nothing goes through a push service.
 * The web build uses notifier.web.ts, which says reminders are not available.
 */
import * as Notifications from 'expo-notifications';
import { AndroidImportance, IosAuthorizationStatus } from 'expo-notifications';
import { Linking, Platform } from 'react-native';

export type PermissionState = 'granted' | 'denied' | 'undetermined' | 'unavailable';

/** Android shows this name in the app's notification settings. */
export const CHANNEL_ID = 'dose-reminders';
export const CHANNEL_NAME = 'Dose reminders';

export type ReminderRequest = {
  identifier: string;
  title: string;
  body: string;
  date: Date;
  data: { kind: 'dose'; url: string };
};

export const available = true;

function stateOf(p: Notifications.NotificationPermissionsStatus): PermissionState {
  if (p.granted) return 'granted';
  if (Platform.OS === 'ios' && p.ios?.status === IosAuthorizationStatus.PROVISIONAL) {
    return 'granted';
  }
  if (p.canAskAgain === false) return 'denied';
  // Android 13 and later start with notifications off, and expo-notifications calls that denied
  // before anyone was asked. While Android will still ask, it is undetermined.
  return p.status === 'denied' && Platform.OS !== 'android' ? 'denied' : 'undetermined';
}

export async function getPermission(): Promise<PermissionState> {
  return stateOf(await Notifications.getPermissionsAsync());
}

export async function requestPermission(): Promise<PermissionState> {
  await ensureChannel(); // Android 13 asks only once a channel exists
  return stateOf(
    await Notifications.requestPermissionsAsync({
      ios: { allowAlert: true, allowSound: true, allowBadge: false },
    }),
  );
}

export async function ensureChannel(): Promise<void> {
  if (Platform.OS !== 'android') return;
  await Notifications.setNotificationChannelAsync(CHANNEL_ID, {
    name: CHANNEL_NAME,
    importance: AndroidImportance.HIGH,
    description: 'When a scheduled dose is coming up, due or overdue',
  });
}

export async function scheduledIds(): Promise<string[]> {
  const all = await Notifications.getAllScheduledNotificationsAsync();
  return all.map((n) => n.identifier);
}

export async function cancel(identifier: string): Promise<void> {
  await Notifications.cancelScheduledNotificationAsync(identifier);
}

export async function schedule(req: ReminderRequest): Promise<void> {
  await Notifications.scheduleNotificationAsync({
    identifier: req.identifier,
    content: { title: req.title, body: req.body, data: req.data, sound: 'default' },
    trigger: {
      type: Notifications.SchedulableTriggerInputTypes.DATE,
      date: req.date,
      channelId: CHANNEL_ID,
    },
  });
}

/** Show reminders while the app is open too. */
export function showWhileOpen(): void {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    }),
  });
}

/** Calls back with the screen to open when a dose reminder is tapped, also one that started the app. */
export function onReminderTapped(open: (url: string) => void): () => void {
  const handle = (response: Notifications.NotificationResponse | null) => {
    const data = response?.notification.request.content.data as { kind?: string; url?: string };
    if (data?.kind === 'dose') open(data.url ?? '/doses');
  };
  const last = Notifications.getLastNotificationResponse();
  if (last) {
    handle(last);
    Notifications.clearLastNotificationResponse();
  }
  const sub = Notifications.addNotificationResponseReceivedListener(handle);
  return () => sub.remove();
}

export function openSystemSettings(): void {
  void Linking.openSettings();
}
