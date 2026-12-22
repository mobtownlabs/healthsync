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
import { Linking } from 'react-native';

import { persistentBackend } from '@/auth/backend';
import type { KeyValueBackend } from '@/auth/tokenStore';

import { HK_PERMISSIONS, HK_READ_TYPES } from './hk/catalog';
import { makeHealthKitReader, type HealthKitApi } from './hk/reader';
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
export function makeAppleHealth(store: KeyValueBackend): HealthConnectNative {
  const asked = async () => {
    try {
      return (await store.getItem(ASKED_KEY)) === '1';
    } catch {
      return false;
    }
  };

  async function grants(): Promise<HcGrants> {
    if (await asked()) return ALL;
    const status = await getRequestStatusForAuthorization(READ);
    return status === AuthorizationRequestStatus.unnecessary ? ALL : NO_GRANTS;
  }

  async function requestPermissions(): Promise<HcGrants> {
    // Resolves once the sheet is closed, true when HealthKit handled the request. An error throws.
    if (!(await requestAuthorization(READ))) return grants();
    await store.setItem(ASKED_KEY, '1').catch(() => undefined);
    return ALL;
  }

  return {
    supported: true,
    platform: 'apple_health',
    name: 'Apple Health',
    availability,
    initialize,
    requestPermissions,
    grants,
    openSettings,
    reader: makeHealthKitReader(api),
  };
}

export const healthConnect: HealthConnectNative = makeAppleHealth(persistentBackend());
