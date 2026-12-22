/**
 * Apple Health (HealthKit) on iPhone, behind the same interface as Health Connect. With
 * background.ios.ts, the only file that loads the library at runtime; the code in hk/ takes it
 * by type only, so the web build never bundles it.
 */
import {
  AuthorizationRequestStatus,
  getRequestStatusForAuthorization,
  isHealthDataAvailableAsync,
  isProtectedDataAvailableAsync,
  queryCategorySamples,
  queryCategorySamplesWithAnchor,
  queryCorrelationSamples,
  queryCorrelationSamplesWithAnchor,
  queryQuantitySamples,
  queryQuantitySamplesWithAnchor,
  queryWorkoutSamples,
  queryWorkoutSamplesWithAnchor,
  requestAuthorization,
  type ObjectTypeIdentifier,
} from '@kingstinct/react-native-healthkit';
import { File, Paths } from 'expo-file-system';
import { Linking } from 'react-native';

import { persistentBackend } from '@/auth/backend';
import type { KeyValueBackend } from '@/auth/tokenStore';

import { HK_PERMISSIONS, HK_READ_TYPES } from './hk/catalog';
import { makeHealthKitReader, type HealthKitApi } from './hk/reader';
import { HealthConnectStorage } from './storage';
import {
  NO_GRANTS,
  type HcAvailability,
  type HcGrants,
  type HealthConnectNative,
} from './native.types';

/** Read only: no toShare, so healthsync never asks to write to Apple Health. */
const READ = { toRead: HK_PERMISSIONS as readonly ObjectTypeIdentifier[] };

async function availability(): Promise<HcAvailability> {
  try {
    return (await isHealthDataAvailableAsync()) ? 'available' : 'unavailable';
  } catch {
    return 'unavailable';
  }
}

/** False while the phone is locked: HealthKit's store cannot be read then, so a run is skipped. */
function initialize(): Promise<boolean> {
  return isProtectedDataAvailableAsync();
}

/** Set once Apple's sheet has been answered. */
const ASKED_KEY = 'healthsync.appleHealth.asked';

/** A mark that this install of the app has run. Deleting the app deletes it. */
export interface InstallMarker {
  exists(): Promise<boolean>;
  create(): Promise<void>;
}

/** A small file in the app's documents, which iOS removes with the app (the keychain stays). */
function documentsMarker(): InstallMarker {
  const file = () => new File(Paths.document, 'healthsync-installed');
  return {
    exists: async () => file().exists,
    create: () => file().write('1'),
  };
}

/**
 * Every type, once the sheet has been answered. Apple never tells an app what it may read, so a
 * refused type simply reads nothing. History is null, never false, so the first sync reads 90 days.
 */
const ALL: HcGrants = {
  types: HK_READ_TYPES.map((t) => t.recordType),
  background: true,
  history: null,
};

/** The Health app, where access is changed under the person's profile, or Settings. */
function openSettings(): void {
  Linking.openURL('x-apple-health://').catch(() => Linking.openSettings().catch(() => undefined));
}

// The library's own types name each identifier exactly; the reader passes the catalog's strings.
const api = {
  queryQuantitySamples,
  queryQuantitySamplesWithAnchor,
  queryCategorySamples,
  queryCategorySamplesWithAnchor,
  queryCorrelationSamples,
  queryCorrelationSamplesWithAnchor,
  queryWorkoutSamples,
  queryWorkoutSamplesWithAnchor,
} as unknown as HealthKitApi;

/**
 * Apple Health with `store` remembering that the sheet was answered. The request status alone is
 * not enough: right after Allow it can still say the sheet should be shown (seen on the simulator),
 * so a request that settles without an error is what counts.
 */
export function makeAppleHealth(
  store: KeyValueBackend,
  install: InstallMarker = documentsMarker(),
): HealthConnectNative {
  /**
   * The keychain outlives the app, but iOS takes HealthKit access away with it. So on the first
   * launch after installing, what an earlier install kept (the sheet answered, switched on, the
   * anchors) is forgotten: Apple's sheet shows again and the first sync reads the 90 days again.
   */
  let prepared: Promise<void> | null = null;
  const prepare = () =>
    (prepared ??= (async () => {
      if (await install.exists().catch(() => true)) return;
      await store.removeItem(ASKED_KEY).catch(() => undefined);
      await new HealthConnectStorage(store).reset().catch(() => undefined);
      await install.create().catch(() => undefined);
    })());

  const asked = async () => {
    try {
      return (await store.getItem(ASKED_KEY)) === '1';
    } catch {
      return false;
    }
  };

  async function grants(): Promise<HcGrants> {
    await prepare();
    if (await asked()) return ALL;
    const status = await getRequestStatusForAuthorization(READ);
    return status === AuthorizationRequestStatus.unnecessary ? ALL : NO_GRANTS;
  }

  async function requestPermissions(): Promise<HcGrants> {
    await prepare();
    // Resolves once the sheet is closed, true when HealthKit handled the request. An error throws.
    if (!(await requestAuthorization(READ))) return grants();
    await store.setItem(ASKED_KEY, '1').catch(() => undefined);
    return ALL;
  }

  return {
    supported: true,
    platform: 'apple_health',
    name: 'Apple Health',
    prepare,
    availability,
    initialize,
    requestPermissions,
    grants,
    openSettings,
    reader: makeHealthKitReader(api),
  };
}

export const healthConnect: HealthConnectNative = makeAppleHealth(persistentBackend());
