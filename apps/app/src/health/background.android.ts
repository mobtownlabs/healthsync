import type { SyncReason } from './service';

export * from './backgroundTask';

/** Android stops a background task after 10 minutes, so end a little before that. */
export const BACKGROUND_RUN_MS = 8 * 60 * 1000;

/** A run is held to the limit above when Android started it in the background. */
export function runsInBackground(reason: SyncReason): boolean {
  return reason === 'background';
}
