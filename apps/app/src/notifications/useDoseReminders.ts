import { router, type Href } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { useApiClient } from '@/auth/AuthProvider';

import * as notifier from './notifier';
import type { PermissionState } from './notifier';
import { syncReminders } from './reminders';

/**
 * Keeps the phone's dose reminders in step with the server while signed in: on start, each time
 * the app comes back to the front, and opens the Doses screen when a reminder is tapped.
 */
export function useDoseReminders(): void {
  const api = useApiClient();

  useEffect(() => {
    if (!notifier.available) return;
    notifier.showWhileOpen();
    const sync = () => void syncReminders(api).catch(() => undefined);
    sync();
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') sync();
    });
    const stopTaps = notifier.onReminderTapped((url) => router.navigate(url as Href));
    return () => {
      sub.remove();
      stopTaps();
    };
  }, [api]);
}

/** The notification permission, with a way to ask for it (after explaining why). */
export function useNotificationPermission() {
  const [permission, setPermission] = useState<PermissionState | null>(null);

  const refresh = useCallback(
    () =>
      notifier
        .getPermission()
        .catch(() => 'unavailable' as const)
        .then(setPermission),
    [],
  );

  useEffect(() => {
    let live = true;
    const load = () =>
      void notifier
        .getPermission()
        .catch(() => 'unavailable' as const)
        .then((p) => {
          if (live) setPermission(p);
        });
    load();
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') load(); // back from the system settings
    });
    return () => {
      live = false;
      sub.remove();
    };
  }, []);

  const request = useCallback(async () => {
    const next = await notifier.requestPermission().catch(() => 'denied' as const);
    setPermission(next);
    return next;
  }, []);

  return { permission, request, refresh, openSettings: notifier.openSystemSettings };
}
