import * as BackgroundTask from 'expo-background-task';
import * as TaskManager from 'expo-task-manager';

export const BACKGROUND_SYNC_TASK = 'healthsync-health-connect-sync';

/** About every 3 hours. Android decides the exact time, and waits for a network connection. */
export const BACKGROUND_INTERVAL_MINUTES = 180;

/** While a first sync is half finished, as often as expo-background-task allows. */
export const CATCH_UP_INTERVAL_MINUTES = 15;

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

/** How often the task is registered to run, or null when it is not registered. */
export async function backgroundSyncEvery(): Promise<number | null> {
  if (!(await TaskManager.isTaskRegisteredAsync(BACKGROUND_SYNC_TASK))) return null;
  const options =
    await TaskManager.getTaskOptionsAsync<BackgroundTask.BackgroundTaskOptions>(
      BACKGROUND_SYNC_TASK,
    );
  return options?.minimumInterval ?? BACKGROUND_INTERVAL_MINUTES;
}

/**
 * Register the task, or change how often it runs. Registering again does not move a run that is
 * already planned, so the task is taken away first. That would also cancel a background run under
 * way, so a new interval is set only while the app is open.
 */
export async function registerBackgroundSync(minutes: number): Promise<void> {
  const status = await BackgroundTask.getStatusAsync();
  if (status !== BackgroundTask.BackgroundTaskStatus.Available) return;
  const current = await backgroundSyncEvery();
  if (current === minutes) return;
  if (current !== null) await BackgroundTask.unregisterTaskAsync(BACKGROUND_SYNC_TASK);
  await BackgroundTask.registerTaskAsync(BACKGROUND_SYNC_TASK, {
    minimumInterval: minutes,
  });
}

export async function unregisterBackgroundSync(): Promise<void> {
  if (await TaskManager.isTaskRegisteredAsync(BACKGROUND_SYNC_TASK)) {
    await BackgroundTask.unregisterTaskAsync(BACKGROUND_SYNC_TASK);
  }
}
