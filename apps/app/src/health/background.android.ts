export * from './backgroundTask';

/** Android stops a background task after 10 minutes, so end a little before that. */
export const BACKGROUND_RUN_MS = 8 * 60 * 1000;
