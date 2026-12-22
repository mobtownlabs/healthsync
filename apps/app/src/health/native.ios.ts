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

/**
 * Apple never tells an app what it may read, only whether its sheet still has to be shown. Once it
 * has been, every type counts as allowed (a refused one simply reads nothing). History is null,
 * never false, so the first sync reads the full 90 days.
 */
async function grants(): Promise<HcGrants> {
  const status = await getRequestStatusForAuthorization(READ);
  if (status !== AuthorizationRequestStatus.unnecessary) return NO_GRANTS;
  return { types: HK_READ_TYPES.map((t) => t.recordType), background: true, history: null };
}

async function requestPermissions(): Promise<HcGrants> {
  await requestAuthorization(READ);
  return grants();
}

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

export const healthConnect: HealthConnectNative = {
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
