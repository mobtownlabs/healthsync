/**
 * Background sync on iPhone. HealthKit background delivery wakes the app when a sent type changes
 * (at most hourly), and expo-background-task runs the same sync about every 3 hours as a fallback.
 *
 * How the library behaves (CoreModule.swift, BackgroundDeliveryManager.swift in 16.2.0):
 * configureBackgroundTypes saves the types and starts observer queries, and on every later launch
 * the pod starts them again before JavaScript loads, holding the app awake 25 seconds per change.
 * Changes that arrive before a listener exists are queued and handed to the first
 * subscribeToChanges for their type. So the listener is added when the bundle loads (src/health/
 * task.ts calls defineBackgroundSync). configureBackgroundTypes also drops every listener, so the
 * old ones are removed before it and new ones added after.
 */
import {
  AuthorizationRequestStatus,
  clearBackgroundTypes,
  configureBackgroundTypes,
  getRequestStatusForAuthorization,
  subscribeToChanges,
  UpdateFrequency,
  type ObjectTypeIdentifier,
  type SampleTypeIdentifier,
} from '@kingstinct/react-native-healthkit';
import { AppState } from 'react-native';

import * as shared from './backgroundTask';
import { HK_BACKGROUND_TYPES, HK_PERMISSIONS } from './hk/catalog';
import type { SyncReason } from './service';

export {
  BACKGROUND_INTERVAL_MINUTES,
  BACKGROUND_SYNC_TASK,
  backgroundSyncEvery,
  CATCH_UP_INTERVAL_MINUTES,
} from './backgroundTask';

/**
 * A HealthKit wake keeps the app about 30 seconds, and the library ends it 25 seconds after the
 * change, which includes starting JavaScript. The run stops sending well before that and carries on
 * next time.
 */
export const BACKGROUND_RUN_MS = 20_000;

/**
 * Whether a run is held to that limit now. On iPhone that depends on the app, not on why the run
 * started: a change in Apple Health starts a 'background' run while the app is open too (observers
 * fire as they start, at every launch, and on every save), and Sync now may join it. A run the
 * person leaves is held to the limit from then on. 'unknown' counts as background, to be safe.
 */
export function runsInBackground(_reason: SyncReason): boolean {
  return AppState.currentState !== 'active' && AppState.currentState !== 'inactive';
}

let run: (() => Promise<boolean>) | null = null;
let listeners: { remove(): void }[] = [];
/** Whether this launch has configured background delivery. */
let configured = false;

function onChange() {
  // A run already under way absorbs this one (syncHealthConnect runs once at a time).
  run?.().catch(() => undefined);
}

function stopListening() {
  for (const l of listeners) l.remove();
  listeners = [];
}

function listen() {
  stopListening();
  for (const id of HK_BACKGROUND_TYPES) {
    try {
      listeners.push(subscribeToChanges(id as SampleTypeIdentifier, onChange));
    } catch {
      // A type this iOS version does not know. The others still listen.
    }
  }
}

export function defineBackgroundSync(next: () => Promise<boolean>) {
  shared.defineBackgroundSync(next);
  run = next;
  // Only once the sheet has been shown, so the bundle loading never asks HealthKit for more.
  getRequestStatusForAuthorization({ toRead: HK_PERMISSIONS as readonly ObjectTypeIdentifier[] })
    .then((status) => {
      if (status === AuthorizationRequestStatus.unnecessary && !listeners.length) listen();
    })
    .catch(() => undefined);
}

export async function registerBackgroundSync(minutes: number): Promise<void> {
  await shared.registerBackgroundSync(minutes);
  if (configured) {
    if (!listeners.length) listen();
    return;
  }
  // Removing a listener after configuring would remove the new one too (same type).
  stopListening();
  try {
    await configureBackgroundTypes([...HK_BACKGROUND_TYPES], UpdateFrequency.hourly);
    configured = true;
  } finally {
    listen();
  }
}

export async function unregisterBackgroundSync(): Promise<void> {
  stopListening();
  configured = false;
  await clearBackgroundTypes();
  await shared.unregisterBackgroundSync();
}
