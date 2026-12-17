import Constants from 'expo-constants';

import { unwrap, type ApiClient } from '@/api/client';
import type { components } from '@/api/schema';
import { appApiClient, appSession } from '@/auth/appSession';
import { persistentBackend } from '@/auth/backend';

import { registerBackgroundSync, unregisterBackgroundSync } from './background';
import { BACKFILL_DAYS, BACKFILL_DAYS_WITH_HISTORY, runSync, type SyncReport } from './engine';
import type { Sample } from './mapping';
import { healthConnect } from './native';
import type { HcAvailability, HcGrants, HealthConnectNative } from './native.types';
import { HealthConnectStorage } from './storage';

/** Opening the app syncs at most this often; Sync now always runs. */
export const OPEN_SYNC_EVERY_MS = 15 * 60 * 1000;

/**
 * How long one request may take. React Native sets no limit on Android, so without this a stalled
 * connection would leave the sync running for good. A request cut off here is tried again.
 */
export const REQUEST_LIMIT_MS = 60_000;

export type SyncReason = 'manual' | 'open' | 'background' | 'connect';

/** Why a run did not happen, as a sentence, or null when it ran. */
export type SyncOutcome = { report: SyncReport | null; skipped: string | null };

export type HealthConnectDeps = {
  native: HealthConnectNative;
  storage: HealthConnectStorage;
  api: () => ApiClient;
  signedIn: () => Promise<boolean>;
  appVersion: string;
  registerBackground: () => Promise<void>;
  unregisterBackground: () => Promise<void>;
  now: () => number;
};

function defaultDeps(): HealthConnectDeps {
  return {
    native: healthConnect,
    storage: new HealthConnectStorage(persistentBackend()),
    api: appApiClient,
    signedIn: async () => (await appSession().accessToken()) !== null,
    appVersion: Constants.expoConfig?.version ?? '',
    registerBackground: registerBackgroundSync,
    unregisterBackground: unregisterBackgroundSync,
    now: Date.now,
  };
}

let deps: HealthConnectDeps | null = null;
const getDeps = () => (deps ??= defaultDeps());

/** Tests swap in fakes. */
export function setHealthConnectDeps(next: HealthConnectDeps | null) {
  deps = next;
  running = null;
  live = { running: false, sent: 0, version: live.version + 1 };
}

// The state screens show, with listeners for useSyncExternalStore.
type Live = { running: boolean; sent: number; version: number };
let live: Live = { running: false, sent: 0, version: 0 };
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

export type HealthConnectState = {
  supported: boolean;
  availability: HcAvailability;
  enabled: boolean;
  grants: HcGrants;
  lastReport: SyncReport | null;
};

export async function getHealthConnectState(): Promise<HealthConnectState> {
  const d = getDeps();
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

/**
 * Sync Health Connect to the server, once at a time: a second call while one runs gets the same
 * result. Skips quietly when Health Connect is off, missing, not allowed, or the person is signed
 * out. Failures are kept in the last report and retried on the next run.
 */
export function syncHealthConnect(reason: SyncReason): Promise<SyncOutcome> {
  if (!running) {
    emit({ running: true, sent: 0 });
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
  if (!d.native.supported) return skip('Health Connect is only on Android.');
  if (!(await d.storage.isEnabled())) return skip('Health Connect is not connected.');
  if (!(await d.signedIn())) return skip('Sign in to sync.');
  if (reason === 'open') {
    const last = await d.storage.lastReport();
    if (last?.ok && d.now() - last.finishedAt < OPEN_SYNC_EVERY_MS) {
      return skip('Synced a few minutes ago.');
    }
  }
  if ((await d.native.availability()) !== 'available') {
    return skip('Health Connect is not available on this phone.');
  }
  if (!(await d.native.initialize())) return skip('Health Connect did not start.');
  const grants = await d.native.grants();
  if (!grants.types.length) {
    return skip('healthsync has no Health Connect permissions. Connect again to allow them.');
  }
  if (reason === 'background' && !grants.background) {
    return skip('Background access is not allowed, so syncing waits until the app is open.');
  }

  const api = d.api();
  const report = await runSync({
    reader: d.native.reader,
    cursors: d.storage,
    granted: new Set(grants.types),
    // Health Connect itself keeps to 30 days unless the history permission was allowed.
    backfillDays: grants.history === false ? BACKFILL_DAYS : BACKFILL_DAYS_WITH_HISTORY,
    now: d.now,
    onProgress: (sent) => emit({ sent }, false),
    post: async (samples: Sample[]) => {
      const limit = new AbortController();
      const timer = setTimeout(() => limit.abort(), REQUEST_LIMIT_MS);
      try {
        return await unwrap(
          api.POST('/api/v1/ingest', {
            body: {
              platform: 'health_connect',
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
  return { report, skipped: null };
}

/**
 * Ask for Health Connect permissions, switch syncing on and run the first sync (the backfill).
 * Returns what was allowed; nothing is switched on when no type was.
 */
export async function connectHealthConnect(): Promise<HcGrants> {
  const d = getDeps();
  if (!(await d.native.initialize())) throw new Error('Health Connect did not start.');
  const grants = await d.native.requestPermissions();
  if (!grants.types.length) return grants;
  await d.storage.setEnabled(true);
  emit({});
  await d.registerBackground().catch(() => undefined);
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
  if (d.native.supported && (await d.storage.isEnabled())) {
    await d.registerBackground().catch(() => undefined);
  }
}
