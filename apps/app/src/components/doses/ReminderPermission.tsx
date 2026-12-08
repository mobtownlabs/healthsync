import { useApiClient } from '@/auth/AuthProvider';
import { AppText, Button, Card, StatusLight } from '@/components/ui';
import { syncReminders } from '@/notifications/reminders';
import { useNotificationPermission } from '@/notifications/useDoseReminders';

const STATE_TEXT = {
  granted: { level: 'ok', label: 'Reminders are on' },
  denied: { level: 'error', label: 'Notifications are off for healthsync' },
  undetermined: { level: 'off', label: 'Reminders are not turned on yet' },
  unavailable: { level: 'off', label: 'Reminders are not available on this device' },
} as const;

/**
 * Dose reminder permission, explained before the system asks. `compact` is the Notifications row
 * in More, which always shows; the Doses screen shows the full card only until reminders are on.
 */
export function ReminderPermission({ compact = false }: { compact?: boolean }) {
  const api = useApiClient();
  const { permission, request, openSettings } = useNotificationPermission();
  if (permission === null) return null;
  if (!compact && permission === 'granted') return null;
  const text = STATE_TEXT[permission];

  async function turnOn() {
    if ((await request()) === 'granted') await syncReminders(api).catch(() => undefined);
  }

  return (
    <Card testID="reminder-permission">
      {compact ? <AppText bold>Notifications</AppText> : <AppText bold>Dose reminders</AppText>}
      <StatusLight level={text.level} label={text.label} />
      {permission === 'unavailable' ? (
        <AppText variant="small" tone="secondary">
          Use the healthsync app on your iPhone or Android phone for dose reminders.
        </AppText>
      ) : null}
      {permission === 'undetermined' ? (
        <>
          <AppText variant="small" tone="secondary">
            healthsync can remind you on this phone before a scheduled dose, when it is due, and
            once if it is overdue. Reminders say only that a dose is due, unless you choose to show
            the medication name for a schedule. Your phone will ask for permission next.
          </AppText>
          <Button title="Turn on reminders" onPress={() => void turnOn()} />
        </>
      ) : null}
      {permission === 'denied' ? (
        <>
          <AppText variant="small" tone="secondary">
            To get dose reminders, allow notifications for healthsync in your phone&apos;s settings.
          </AppText>
          <Button title="Open settings" variant="secondary" onPress={openSettings} />
        </>
      ) : null}
      {permission === 'granted' ? (
        <>
          <AppText variant="small" tone="secondary">
            Reminders follow the schedules on the Doses screen. To stop them, turn off a schedule or
            change notifications in your phone&apos;s settings.
          </AppText>
          <Button title="Open settings" variant="link" onPress={openSettings} />
        </>
      ) : null}
    </Card>
  );
}
