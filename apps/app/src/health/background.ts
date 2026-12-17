/**
 * The background sync is Android only (background.android.ts). On iPhone and the web these do
 * nothing, so expo-task-manager is never loaded there.
 */
export const BACKGROUND_SYNC_TASK = 'healthsync-health-connect-sync';
export const BACKGROUND_INTERVAL_MINUTES = 180;
export const CATCH_UP_INTERVAL_MINUTES = 15;

export function defineBackgroundSync(_run: () => Promise<boolean>) {}

export async function backgroundSyncEvery(): Promise<number | null> {
  return null;
}

export async function registerBackgroundSync(_minutes: number): Promise<void> {}

export async function unregisterBackgroundSync(): Promise<void> {}
