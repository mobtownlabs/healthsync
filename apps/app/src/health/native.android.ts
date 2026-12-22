import {
  aggregateRecord,
  getChanges,
  getGrantedPermissions,
  getSdkStatus,
  initialize as initializeClient,
  openHealthConnectSettings,
  readRecords,
  requestPermission,
  SdkAvailabilityStatus,
  type Permission,
} from 'react-native-health-connect';

import { HC_DATA_TYPES, type HcRecordType } from './catalog';
import type { HealthConnectReader } from './engine';
import type { HcAvailability, HcGrants, HealthConnectNative } from './native.types';
import type { AnyRecord, WorkoutTotals } from './records';

/** Read permissions only. healthsync never writes to Health Connect. */
const READ_PERMISSIONS: Permission[] = HC_DATA_TYPES.map((t) => ({
  accessType: 'read',
  recordType: t.recordType,
}));

const ALL_REQUESTED = [
  ...READ_PERMISSIONS,
  { accessType: 'read', recordType: 'ReadHealthDataHistory' } as const,
  { accessType: 'read', recordType: 'BackgroundAccessPermission' } as const,
];

const known = new Set<string>(HC_DATA_TYPES.map((t) => t.recordType));

let ready: Promise<boolean> | null = null;

function initialize(): Promise<boolean> {
  if (!ready) {
    ready = initializeClient().catch(() => {
      ready = null;
      return false;
    });
  }
  return ready;
}

async function availability(): Promise<HcAvailability> {
  try {
    const status = await getSdkStatus();
    if (status === SdkAvailabilityStatus.SDK_AVAILABLE) return 'available';
    if (status === SdkAvailabilityStatus.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
      return 'needs_update';
    }
    return 'unavailable';
  } catch {
    return 'unavailable';
  }
}

function toGrants(list: { accessType: string; recordType: string }[]): HcGrants {
  const types: HcRecordType[] = [];
  let background = false;
  let history: boolean | null = null;
  for (const p of list) {
    if (p.accessType !== 'read') continue;
    if (p.recordType === 'BackgroundAccessPermission') background = true;
    else if (p.recordType === 'ReadHealthDataHistory') history = true;
    else if (known.has(p.recordType)) types.push(p.recordType as HcRecordType);
  }
  return { types, background, history };
}

async function grants(): Promise<HcGrants> {
  if (!(await initialize())) return { types: [], background: false, history: false };
  return toGrants(await getGrantedPermissions());
}

async function requestPermissions(): Promise<HcGrants> {
  if (!(await initialize())) return { types: [], background: false, history: false };
  return toGrants(await requestPermission(ALL_REQUESTED));
}

const iso = (ms: number) => new Date(ms).toISOString();

async function aggregateOr<T>(run: () => Promise<T>): Promise<T | null> {
  try {
    return await run();
  } catch {
    return null; // not allowed, or nothing recorded
  }
}

const reader: HealthConnectReader = {
  async readRecords(type, startMs, endMs, pageToken) {
    await initialize();
    const res = await readRecords(type, {
      timeRangeFilter: { operator: 'between', startTime: iso(startMs), endTime: iso(endMs) },
      // Newest first, by start time. The engine saves its place by that order.
      ascendingOrder: false,
      pageSize: 1000,
      pageToken,
    });
    return { records: res.records as unknown as AnyRecord[], pageToken: res.pageToken };
  },

  async getChanges(type, token) {
    await initialize();
    const res = await getChanges({ changesToken: token, recordTypes: [type] });
    return {
      upserted: res.upsertionChanges.map((c) => c.record as unknown as AnyRecord),
      deleted: res.deletionChanges.length,
      nextToken: res.nextChangesToken,
      expired: res.changesTokenExpired,
      hasMore: res.hasMore,
    };
  },

  async workoutTotals(startTime, endTime): Promise<WorkoutTotals> {
    await initialize();
    const timeRangeFilter = { operator: 'between' as const, startTime, endTime };
    const distance = await aggregateOr(() =>
      aggregateRecord({ recordType: 'Distance', timeRangeFilter }),
    );
    const active = await aggregateOr(() =>
      aggregateRecord({ recordType: 'ActiveCaloriesBurned', timeRangeFilter }),
    );
    let energyKcal = active?.ACTIVE_CALORIES_TOTAL?.inKilocalories ?? null;
    if (!energyKcal) {
      const total = await aggregateOr(() =>
        aggregateRecord({ recordType: 'TotalCaloriesBurned', timeRangeFilter }),
      );
      energyKcal = total?.ENERGY_TOTAL?.inKilocalories ?? null;
    }
    return { distanceMeters: distance?.DISTANCE?.inMeters ?? null, energyKcal };
  },
};

export const healthConnect: HealthConnectNative = {
  supported: true,
  platform: 'health_connect',
  name: 'Health Connect',
  availability,
  initialize,
  requestPermissions,
  grants,
  openSettings: () => openHealthConnectSettings(),
  reader,
};
