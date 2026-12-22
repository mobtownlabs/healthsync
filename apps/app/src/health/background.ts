import type { SyncReason } from './service';

/**
 * The background sync runs on Android (background.android.ts) and iPhone (background.ios.ts). On
 * the web these do nothing, so expo-task-manager and HealthKit are never loaded there.
 */
export const BACKGROUND_SYNC_TASK = 'healthsync-health-connect-sync';
export const BACKGROUND_INTERVAL_MINUTES = 180;
export const CATCH_UP_INTERVAL_MINUTES = 15;
export const BACKGROUND_RUN_MS = 8 * 60 * 1000;

export function runsInBackground(reason: SyncReason): boolean {
  return reason === 'background';
}

export function defineBackgroundSync(_run: () => Promise<boolean>) {}

export async function backgroundSyncEvery(): Promise<number | null> {
  return null;
}

export async function registerBackgroundSync(_minutes: number): Promise<void> {}

export async function unregisterBackgroundSync(): Promise<void> {}
