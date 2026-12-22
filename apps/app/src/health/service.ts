import Constants from 'expo-constants';

import { unwrap, type ApiClient } from '@/api/client';
import type { components } from '@/api/schema';
import { appApiClient, appSession } from '@/auth/appSession';
import { persistentBackend } from '@/auth/backend';

import {
  BACKGROUND_INTERVAL_MINUTES,
  BACKGROUND_RUN_MS,
  backgroundSyncEvery,
  CATCH_UP_INTERVAL_MINUTES,
  registerBackgroundSync,
  runsInBackground,
  unregisterBackgroundSync,
} from './background';
import type { HcRecordType } from './catalog';
import {
  BACKFILL_DAYS,
  BACKFILL_DAYS_WITH_HISTORY,
  RETRY_WAITS_MS,
  runSync,
  type SyncReport,
} from './engine';
import type { Sample } from './mapping';
import { healthConnect } from './native';
import type { HcAvailability, HcGrants, HealthConnectNative, PhonePlatform } from './native.types';
import { HealthConnectStorage } from './storage';

/** Opening the app syncs at most this often; Sync now always runs. */
export const OPEN_SYNC_EVERY_MS = 15 * 60 * 1000;

/**
 * How long one request may take. React Native sets no limit on Android, so without this a stalled
 * connection would leave the sync running for good. A request cut off here is tried again.
 */
export const REQUEST_LIMIT_MS = 60_000;

/** How long a background run may take, set by the platform (see background.android.ts and .ios.ts). */
export { BACKGROUND_RUN_MS };

/** The card's count moves at most this often while a sync sends. */
export const PROGRESS_EVERY_MS = 1000;

export type SyncReason = 'manual' | 'open' | 'background' | 'connect';

/** Why a run did not happen, as a sentence, or null when it ran. */
export type SyncOutcome = { report: SyncReport | null; skipped: string | null };

export type HealthConnectDeps = {
  native: HealthConnectNative;
  storage: HealthConnectStorage;
  api: () => ApiClient;
  signedIn: () => Promise<boolean>;
  /**
   * The signed-in account's id, null when no one is signed in. Throws when it cannot be found
   * out. What the phone keeps is tied to it (see HealthConnectStorage.claim).
   */
  account: () => Promise<string | null>;
  appVersion: string;
  /** Register the background task to run about every so many minutes, or change how often. */
  registerBackground: (minutes: number) => Promise<void>;
  /** How often it is registered to run, null when it is not. */
  backgroundEvery: () => Promise<number | null>;
  unregisterBackground: () => Promise<void>;
  /**
   * Whether a run for this reason is held to BACKGROUND_RUN_MS, without retry pauses, right now.
   * Android: when it started in the background. iPhone: while the app is in the background.
   */
  runsInBackground: (reason: SyncReason) => boolean;
  now: () => number;
};

/**
 * The signed-in account's id from GET /api/v1/me, asked once per access token: a new token may
 * be someone else's, and one sync in the background has no time for a request each run.
 */
export function accountFrom(
  accessToken: () => Promise<string | null>,
  me: () => Promise<{ id: number }>,
): () => Promise<string | null> {
  let known: { token: string; id: string } | null = null;
  return async () => {
    const token = await accessToken();
    if (!token) return null;
    if (known?.token !== token) known = { token, id: String((await me()).id) };
    return known.id;
  };
}

function defaultDeps(): HealthConnectDeps {
  return {
    native: healthConnect,
    storage: new HealthConnectStorage(persistentBackend()),
    api: appApiClient,
    signedIn: async () => (await appSession().accessToken()) !== null,
    account: accountFrom(
      () => appSession().accessToken(),
      () => unwrap(appApiClient().GET('/api/v1/me')),
    ),
    appVersion: Constants.expoConfig?.version ?? '',
    registerBackground: registerBackgroundSync,
    backgroundEvery: backgroundSyncEvery,
    unregisterBackground: unregisterBackgroundSync,
    runsInBackground,
    now: Date.now,
  };
}

let deps: HealthConnectDeps | null = null;
const getDeps = () => (deps ??= defaultDeps());

/** Tests swap in fakes. */
export function setHealthConnectDeps(next: HealthConnectDeps | null) {
  deps = next;
  running = null;
  live = { running: false, sent: 0, sending: null, version: live.version + 1 };
}

// The state screens show, with listeners for useSyncExternalStore.
type Live = {
  running: boolean;
  sent: number;
  /** The type being sent, null before the first batch. */
  sending: HcRecordType | null;
  version: number;
};
let live: Live = { running: false, sent: 0, sending: null, version: 0 };
const listeners = new Set<() => void>();
/** `version` tells screens to read the state again, which progress alone does not need. */
function emit(patch: Partial<Live>, reread = true) {
  live = { ...live, ...patch, version: live.version + (reread ? 1 : 0) };
  for (const l of listeners) l();
}
export function subscribeHealthConnect(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
export function getLiveState(): Live {
  return live;
}

/** Which phone health store this device uses, from the current deps so tests and screens agree. */
export function phoneHealth(): { supported: boolean; platform: PhonePlatform; name: string } {
  const { supported, platform, name } = getDeps().native;
  return { supported, platform, name };
}

export type HealthConnectState = {
  supported: boolean;
  availability: HcAvailability;
  enabled: boolean;
  grants: HcGrants;
  lastReport: SyncReport | null;
};

export async function getHealthConnectState(): Promise<HealthConnectState> {
  const d = getDeps();
  await d.native.prepare?.();
  const availability = await d.native.availability();
  const enabled = await d.storage.isEnabled();
  const grants =
    availability === 'available'
      ? await d.native.grants().catch(() => ({ types: [], background: false, history: false }))
      : { types: [], background: false, history: false };
  return {
    supported: d.native.supported,
    availability,
    enabled,
    grants,
    lastReport: await d.storage.lastReport(),
  };
}

let running: Promise<SyncOutcome> | null = null;

// Ends the pause before a failed batch is tried again, when there is one.
let endPause: (() => void) | null = null;
const pause = (ms: number) =>
  new Promise<void>((resolve) => {
    const end = () => {
      clearTimeout(timer);
      endPause = null;
      resolve();
    };
    const timer = setTimeout(end, ms);
    endPause = end;
  });

/**
 * Sync Health Connect to the server, once at a time: a second call while one runs gets the same
 * result, and a run waiting to try again does so at once, so that coming back to the app carries
 * on without a wait. Skips quietly when Health Connect is off, missing, not allowed, or the person
 * is signed out. Failures are kept in the last report and retried on the next run.
 */
export function syncHealthConnect(reason: SyncReason): Promise<SyncOutcome> {
  if (running) {
    endPause?.();
  } else {
    emit({ running: true, sent: 0, sending: null });
    running = doSync(reason).finally(() => {
      running = null;
      emit({ running: false });
    });
  }
  return running;
}

const skip = (why: string): SyncOutcome => ({ report: null, skipped: why });

async function doSync(reason: SyncReason): Promise<SyncOutcome> {
  const d = getDeps();
  if (!d.native.supported) return skip(`${d.native.name} is only on Android.`);
  await d.native.prepare?.();
  if (!(await d.storage.isEnabled())) return skip(`${d.native.name} is not connected.`);
  if (!(await d.signedIn())) return skip('Sign in to sync.');
  let account: string | null;
  try {
    account = await d.account();
  } catch {
    return skip('Could not check which account is signed in. The next sync tries again.');
  }
  if (account === null) return skip('Sign in to sync.');
  // Someone else's: forgotten, and this person connects for themselves.
  if (!(await d.storage.claim(account))) return skip(`${d.native.name} is not connected.`);
  if ((await d.native.availability()) !== 'available') {
    return skip(`${d.native.name} is not available on this phone.`);
  }
  if (!(await d.native.initialize())) return skip(`${d.native.name} did not start.`);
  const grants = await d.native.grants();
  if (!grants.types.length) {
    return skip(`healthsync has no ${d.native.name} permissions. Connect again to allow them.`);
  }
  if (reason === 'background' && !grants.background) {
    return skip('Background access is not allowed, so syncing waits until the app is open.');
  }

  // A half-finished first sync is never held back: it carries on as soon as it may.
  const unfinished = await d.storage.unfinished(grants.types);
  const last = await d.storage.lastReport();
  if (last?.ok && !last.more && !unfinished.length) {
    const ago = d.now() - last.finishedAt;
    if (reason === 'open' && ago < OPEN_SYNC_EVERY_MS) return skip('Synced a few minutes ago.');
    // The task still runs often from when there was more to send. Only opening the app can slow it
    // down again (see registerBackgroundSync), so until then keep to the usual pace here.
    if (
      reason === 'background' &&
      ago < BACKGROUND_INTERVAL_MINUTES * 60_000 &&
      (await d.backgroundEvery().catch(() => null)) === CATCH_UP_INTERVAL_MINUTES
    ) {
      return skip('Synced less than 3 hours ago.');
    }
  }
  const inBackground = () => d.runsInBackground(reason);
  const setPace = async (types: HcRecordType[]) => {
    if (inBackground() || !grants.background) return;
    const minutes = types.length ? CATCH_UP_INTERVAL_MINUTES : BACKGROUND_INTERVAL_MINUTES;
    await d.registerBackground(minutes).catch(() => undefined);
  };
  // Before the run, because it may be cut off at any moment.
  await setPace(unfinished);

  const api = d.api();
  // When the run was first seen in the background, held to BACKGROUND_RUN_MS from then.
  let limitedSince: number | null = null;
  const outOfTime = () => {
    if (!inBackground()) {
      limitedSince = null;
      return false;
    }
    limitedSince ??= d.now();
    return d.now() - limitedSince > BACKGROUND_RUN_MS;
  };
  outOfTime();
  let shownAt = 0;
  const report = await runSync({
    reader: d.native.reader,
    sourceName: d.native.name,
    cursors: d.storage,
    granted: new Set(grants.types),
    // Health Connect itself keeps to 30 days unless the history permission was allowed.
    backfillDays: grants.history === false ? BACKFILL_DAYS : BACKFILL_DAYS_WITH_HISTORY,
    now: d.now,
    onProgress: (sent, sending) => {
      if (sending === live.sending && d.now() - shownAt < PROGRESS_EVERY_MS) return;
      shownAt = d.now();
      emit({ sent, sending }, false);
    },
    wait: pause,
    // React Native runs no timers while the app is in the background, so a pause there would
    // never end. The next run tries again instead.
    retryWaits: () => (inBackground() ? [] : RETRY_WAITS_MS),
    shouldStop: outOfTime,
    post: async (samples: Sample[]) => {
      const limit = new AbortController();
      const timer = setTimeout(() => limit.abort(), REQUEST_LIMIT_MS);
      try {
        return await unwrap(
          api.POST('/api/v1/ingest', {
            body: {
              platform: d.native.platform,
              app_version: d.appVersion,
              // Fields left out take the server's defaults.
              samples: samples as components['schemas']['IngestIn']['samples'],
            },
            signal: limit.signal,
          }),
        );
      } finally {
        clearTimeout(timer);
      }
    },
  });
  await d.storage.saveReport(report);
  // A type that cannot be read is no reason to wake the phone more often.
  const left = await d.storage.unfinished(grants.types);
  await setPace(left.filter((type) => !report.byType[type]?.error));
  return { report, skipped: null };
}

/**
 * Ask for Health Connect permissions, switch syncing on and run the first sync (the backfill).
 * Returns what was allowed; nothing is switched on when no type was.
 */
export async function connectHealthConnect(): Promise<HcGrants> {
  const d = getDeps();
  await d.native.prepare?.();
  if (!(await d.native.initialize())) throw new Error(`${d.native.name} did not start.`);
  const grants = await d.native.requestPermissions();
  if (!grants.types.length) return grants;
  // Another account's place is forgotten, so this one starts with a backfill. Change permissions
  // keeps one's own. When the account cannot be told, the next sync checks it before sending.
  const account = await d.account().catch(() => null);
  if (account !== null) await d.storage.claim(account);
  await d.storage.setEnabled(true);
  emit({});
  await d.registerBackground(BACKGROUND_INTERVAL_MINUTES).catch(() => undefined);
  return grants;
}

/**
 * Stop syncing: switch off, forget the cursors and the last report, stop the background task.
 * Health Connect permissions stay until the person removes them in Health Connect's settings.
 */
export async function disconnectHealthConnect(): Promise<void> {
  const d = getDeps();
  await d.storage.reset();
  await d.unregisterBackground().catch(() => undefined);
  emit({});
}

export function openHealthConnectSettings(): void {
  getDeps().native.openSettings();
}

/** At start-up: keep the background task registered while syncing is on. */
export async function ensureBackgroundSync(): Promise<void> {
  const d = getDeps();
  if (!d.native.supported) return;
  await d.native.prepare?.();
  if (!(await d.storage.isEnabled())) return;
  // Leave the pace alone when it is registered, the next sync sets it.
  if ((await d.backgroundEvery().catch(() => null)) === null) {
    await d.registerBackground(BACKGROUND_INTERVAL_MINUTES).catch(() => undefined);
  }
}
