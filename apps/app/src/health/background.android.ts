import * as BackgroundTask from 'expo-background-task';
import * as TaskManager from 'expo-task-manager';

export const BACKGROUND_SYNC_TASK = 'healthsync-health-connect-sync';

/** About every 3 hours. Android decides the exact time, and waits for a network connection. */
export const BACKGROUND_INTERVAL_MINUTES = 180;

/**
 * Define the background task. It must run when the JavaScript bundle loads (src/app/_layout.tsx
 * imports src/health/task.ts), because Android can start the app just to run it. WorkManager runs
 * it only with a network connection and holds it back in Doze and battery saver, so a failed or
 * skipped run simply waits for the next one.
 */
export function defineBackgroundSync(run: () => Promise<boolean>) {
  if (TaskManager.isTaskDefined(BACKGROUND_SYNC_TASK)) return;
  TaskManager.defineTask(BACKGROUND_SYNC_TASK, async () => {
    try {
      return (await run())
        ? BackgroundTask.BackgroundTaskResult.Success
        : BackgroundTask.BackgroundTaskResult.Failed;
    } catch {
      return BackgroundTask.BackgroundTaskResult.Failed;
    }
  });
}

export async function registerBackgroundSync(): Promise<void> {
  const status = await BackgroundTask.getStatusAsync();
  if (status !== BackgroundTask.BackgroundTaskStatus.Available) return;
  if (await TaskManager.isTaskRegisteredAsync(BACKGROUND_SYNC_TASK)) return;
  await BackgroundTask.registerTaskAsync(BACKGROUND_SYNC_TASK, {
    minimumInterval: BACKGROUND_INTERVAL_MINUTES,
  });
}

export async function unregisterBackgroundSync(): Promise<void> {
  if (await TaskManager.isTaskRegisteredAsync(BACKGROUND_SYNC_TASK)) {
    await BackgroundTask.unregisterTaskAsync(BACKGROUND_SYNC_TASK);
  }
}
