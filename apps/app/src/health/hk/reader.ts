/**
 * Apple Health (HealthKit) as the engine's HealthConnectReader. Window reads are sample queries,
 * newest first. Changes are anchored queries, and the anchors, one per identifier, stored as JSON,
 * play the part of Health Connect's changes token. Only `import type` of the library here, so the
 * web build never bundles it: native.ios.ts passes the real query functions in.
 */
import type { HcRecordType } from '../catalog';
import { BACKFILL_DAYS_WITH_HISTORY, StoreLocked, type HealthConnectReader } from '../engine';
import type { AnyRecord } from '../records';
import { HK_READ_TYPES, type HkReadType } from './catalog';
import {
  bloodPressureRecords,
  heartRateRecords,
  nutritionRecords,
  quantityRecords,
  sleepRecords,
  workoutRecords,
  type HkCategory,
  type HkCorrelation,
  type HkQuantity,
  type HkSample,
  type HkWorkout,
} from './convert';

type Anchored<T> = {
  deletedSamples: readonly unknown[];
  newAnchor: string;
} & T;

/** The library functions the reader uses, so tests pass a fake. native.ios.ts passes the real ones. */
export type HealthKitApi = {
  queryQuantitySamples(
    id: string,
    o: { filter?: object; limit: number; ascending?: boolean; unit?: string },
  ): Promise<readonly HkQuantity[]>;
  queryQuantitySamplesWithAnchor(
    id: string,
    o: { filter?: object; limit: number; anchor?: string; unit?: string },
  ): Promise<Anchored<{ samples: readonly HkQuantity[] }>>;
  queryCategorySamples(
    id: string,
    o: { filter?: object; limit: number; ascending?: boolean },
  ): Promise<readonly HkCategory[]>;
  queryCategorySamplesWithAnchor(
    id: string,
    o: { filter?: object; limit: number; anchor?: string },
  ): Promise<Anchored<{ samples: readonly HkCategory[] }>>;
  queryCorrelationSamples(
    id: string,
    o: { filter?: object; limit: number; ascending?: boolean },
  ): Promise<readonly HkCorrelation[]>;
  queryCorrelationSamplesWithAnchor(
    id: string,
    o: { filter?: object; limit: number; anchor?: string },
  ): Promise<Anchored<{ correlations: readonly HkCorrelation[] }>>;
  queryWorkoutSamples(o: {
    filter?: object;
    limit: number;
    ascending?: boolean;
  }): Promise<readonly WorkoutLike[]>;
  queryWorkoutSamplesWithAnchor(o: {
    filter?: object;
    limit: number;
    anchor?: string;
  }): Promise<Anchored<{ workouts: readonly WorkoutLike[] }>>;
};

/** A workout as the library returns it: a native object, read with toJSON and then released. */
export type WorkoutLike = { toJSON(): HkWorkout; dispose?(): void };

/** The changes token: an anchor per identifier, and the earliest date a change is read from. */
export type HkToken = { anchors: Record<string, string | null>; floor: number };

export const PAGE_SIZE = 1000;
/** The library reads every match for a limit of 0. */
const WHOLE = 0;
const DAY_MS = 24 * 60 * 60 * 1000;
/** A changed sleep sample is re-read with this much either side, so its whole night comes back. */
const NIGHT_MARGIN_MS = 12 * 60 * 60 * 1000;
/**
 * A changed meal is re-read with this much either side. HealthKit's end date leaves out a sample
 * that starts on it, and food apps often save a meal at one instant, so [start, end] alone would
 * find nothing.
 */
const MEAL_MARGIN_MS = 1000;
/** What the library throws for an anchor it cannot decode (Anchors.swift). A locked store differs. */
const BAD_ANCHOR = /Invalid base64 string|Error recreating HKQueryAnchor/;
/**
 * HealthKit's errorDatabaseInaccessible (code 6): the iPhone locked and closed the store. The
 * library passes the NSError as text, "Error Domain=com.apple.healthkit Code=6 ...".
 */
const LOCKED = /Domain=com\.apple\.healthkit Code=6\b|Protected health data is inaccessible/;

/** A locked store stops the whole run (see StoreLocked). Any other error goes on as it was. */
async function unlessLocked<T>(read: () => Promise<T>): Promise<T> {
  try {
    return await read();
  } catch (err) {
    if (err instanceof Error && LOCKED.test(err.message)) throw new StoreLocked();
    throw err;
  }
}
const expired = () => ({ upserted: [], deleted: 0, nextToken: '', expired: true, hasMore: false });

export function encodeToken(t: HkToken): string {
  return JSON.stringify(t);
}

/** The token, or null when it is missing or damaged. */
export function decodeToken(s: string | undefined): HkToken | null {
  if (!s) return null;
  let value: unknown;
  try {
    value = JSON.parse(s);
  } catch {
    return null;
  }
  if (!value || typeof value !== 'object') return null;
  const { anchors, floor } = value as { anchors?: unknown; floor?: unknown };
  if (typeof floor !== 'number' || !Number.isFinite(floor)) return null;
  if (!anchors || typeof anchors !== 'object' || Array.isArray(anchors)) return null;
  for (const a of Object.values(anchors)) if (a !== null && typeof a !== 'string') return null;
  return { anchors: anchors as Record<string, string | null>, floor };
}

type DateFilter = { date: { startDate: Date; endDate?: Date } };
type Found = { samples: readonly HkSample[]; deleted: number; newAnchor: string };

const startOf = (s: HkSample) => new Date(s.startDate).getTime();
const endOf = (s: HkSample) => new Date(s.endDate).getTime();
const unitOf = (t: HkReadType, id: string) => t.units?.[id] ?? t.unit;
/** Spread into options, so an absent value is left out rather than sent as undefined. */
const given = <K extends string>(key: K, value: string | undefined) =>
  value === undefined ? {} : ({ [key]: value } as Record<K, string>);

/** Read each workout, then release the native object, even when reading one fails. */
function readWorkouts(proxies: readonly WorkoutLike[]): HkWorkout[] {
  try {
    return proxies.map((p) => p.toJSON());
  } finally {
    for (const p of proxies) p.dispose?.();
  }
}

/** Types read a page at a time. The others are read whole, so a night or a meal is never split. */
const paged = (t: HkReadType) => t.kind === 'quantity' && t.query.length === 1;

function toRecords(type: HcRecordType, samples: readonly HkSample[]): AnyRecord[] {
  switch (type) {
    case 'HeartRate':
      return heartRateRecords(samples as HkQuantity[]);
    case 'Nutrition':
      return nutritionRecords(samples as HkQuantity[]);
    case 'SleepSession':
      return sleepRecords(samples as HkCategory[]);
    case 'BloodPressure':
      return bloodPressureRecords(samples as HkCorrelation[]);
    case 'ExerciseSession':
      return workoutRecords(samples as HkWorkout[]);
    default:
      return quantityRecords(type, samples as HkQuantity[]);
  }
}

/** The span from the earliest start to the latest end, or null when no date can be read. */
function span(samples: readonly HkSample[]): { start: number; end: number } | null {
  const starts = samples.map(startOf).filter(Number.isFinite);
  const ends = samples.map(endOf).filter(Number.isFinite);
  if (!starts.length || !ends.length) return null;
  return { start: Math.min(...starts), end: Math.max(...ends) };
}

const overlaps = (r: AnyRecord, s: HkSample) => {
  const start = Date.parse(r.startTime ?? '');
  const end = Date.parse(r.endTime ?? '');
  return start <= endOf(s) && startOf(s) <= end;
};

export function makeHealthKitReader(
  api: HealthKitApi,
  opts: { now?: () => number; floorDays?: number } = {},
): HealthConnectReader {
  const now = opts.now ?? Date.now;
  const floorDays = opts.floorDays ?? BACKFILL_DAYS_WITH_HISTORY;
  const entry = (type: HcRecordType) => HK_READ_TYPES.find((t) => t.recordType === type);

  /** One identifier's samples in a window, newest first. */
  async function query(
    t: HkReadType,
    id: string,
    filter: DateFilter,
    limit: number,
  ): Promise<readonly HkSample[]> {
    const o = { filter, limit, ascending: false };
    switch (t.kind) {
      case 'quantity':
        return api.queryQuantitySamples(id, { ...o, ...given('unit', unitOf(t, id)) });
      case 'category':
        return api.queryCategorySamples(id, o);
      case 'correlation':
        return api.queryCorrelationSamples(id, o);
      case 'workout':
        return readWorkouts(await api.queryWorkoutSamples(o));
    }
  }

  /** Every identifier of a type, read whole. */
  async function queryAll(t: HkReadType, filter: DateFilter): Promise<HkSample[]> {
    const all: HkSample[] = [];
    for (const id of t.query) all.push(...(await query(t, id, filter, WHOLE)));
    return all;
  }

  /** One identifier's samples saved or changed after the anchor. */
  async function anchored(
    t: HkReadType,
    id: string,
    filter: DateFilter,
    limit: number,
    anchor?: string,
  ): Promise<Found> {
    const o = { filter, limit, ...given('anchor', anchor) };
    switch (t.kind) {
      case 'quantity': {
        const res = await api.queryQuantitySamplesWithAnchor(id, {
          ...o,
          ...given('unit', unitOf(t, id)),
        });
        return {
          samples: res.samples,
          deleted: res.deletedSamples.length,
          newAnchor: res.newAnchor,
        };
      }
      case 'category': {
        const res = await api.queryCategorySamplesWithAnchor(id, o);
        return {
          samples: res.samples,
          deleted: res.deletedSamples.length,
          newAnchor: res.newAnchor,
        };
      }
      case 'correlation': {
        const res = await api.queryCorrelationSamplesWithAnchor(id, o);
        return {
          samples: res.correlations,
          deleted: res.deletedSamples.length,
          newAnchor: res.newAnchor,
        };
      }
      case 'workout': {
        const res = await api.queryWorkoutSamplesWithAnchor(o);
        return {
          samples: readWorkouts(res.workouts),
          deleted: res.deletedSamples.length,
          newAnchor: res.newAnchor,
        };
      }
    }
  }

  /**
   * The records for changed samples. A night or a meal is read again around them and returned
   * whole, because a change may bring only one of its stages or nutrients. Every record that
   * overlaps a changed sample is returned (the server ignores one it already has).
   */
  async function changedRecords(t: HkReadType, changed: readonly HkSample[]): Promise<AnyRecord[]> {
    const type = t.recordType;
    if (type !== 'SleepSession' && type !== 'Nutrition') return toRecords(type, changed);
    const around = span(changed);
    if (!around) return [];
    const margin = type === 'SleepSession' ? NIGHT_MARGIN_MS : MEAL_MARGIN_MS;
    const samples = await queryAll(t, {
      date: { startDate: new Date(around.start - margin), endDate: new Date(around.end + margin) },
    });
    return toRecords(type, samples).filter((r) => changed.some((s) => overlaps(r, s)));
  }

  const reader: HealthConnectReader = {
    async readRecords(type, startMs, endMs, pageToken) {
      const t = entry(type);
      if (!t || !t.query.length) return { records: [] };
      const filter = {
        date: {
          startDate: new Date(startMs),
          endDate: new Date(pageToken ? Number(pageToken) : endMs),
        },
      };
      if (!paged(t)) return { records: toRecords(type, await queryAll(t, filter)) };

      const samples = await query(t, t.query[0] as string, filter, PAGE_SIZE);
      const records = toRecords(type, samples);
      if (samples.length < PAGE_SIZE) return { records };
      const oldest = Math.min(...samples.map(startOf).filter(Number.isFinite));
      // A page that reaches the window's start has nothing older to read.
      if (!(oldest > startMs)) return { records };
      // HealthKit's end date excludes samples that start on it, so the next page ends just past
      // the oldest start: one that shares it is read again (a duplicate) rather than lost.
      return { records, pageToken: String(oldest + 1) };
    },

    async getChanges(type, token) {
      const t = entry(type);
      const ids = t?.query ?? [];
      if (token === undefined) {
        const at = now();
        const anchors: Record<string, string | null> = {};
        // An anchor from a query that reads nothing. Should HealthKit give its initial anchor for
        // an empty result, the floor keeps the next changes to at most the backfill again.
        for (const id of ids) {
          if (!t) break;
          anchors[id] = (await anchored(t, id, { date: { startDate: new Date(at) } }, 1)).newAnchor;
        }
        return {
          upserted: [],
          deleted: 0,
          nextToken: encodeToken({ anchors, floor: at - floorDays * DAY_MS }),
          expired: false,
          hasMore: false,
        };
      }

      const state = decodeToken(token);
      if (!state) return expired();
      const filter = { date: { startDate: new Date(state.floor) } };
      const anchors = { ...state.anchors };
      const changed: HkSample[] = [];
      let deleted = 0;
      let hasMore = false;
      for (const id of ids) {
        if (!t) break;
        let res: Found;
        try {
          res = await anchored(t, id, filter, PAGE_SIZE, state.anchors[id] ?? undefined);
        } catch (err) {
          // Retrying the same anchor would fail every run, so the engine reads a window again.
          if (err instanceof Error && BAD_ANCHOR.test(err.message)) return expired();
          throw err;
        }
        changed.push(...res.samples);
        deleted += res.deleted;
        anchors[id] = res.newAnchor;
        if (res.samples.length >= PAGE_SIZE) hasMore = true;
      }
      return {
        upserted: t && changed.length ? await changedRecords(t, changed) : [],
        deleted,
        nextToken: encodeToken({ anchors, floor: state.floor }),
        expired: false,
        hasMore,
      };
    },

    // Workouts carry their own energy and distance.
    async workoutTotals() {
      return {};
    },
  };
  return {
    readRecords: (...args) => unlessLocked(() => reader.readRecords(...args)),
    getChanges: (...args) => unlessLocked(() => reader.getChanges(...args)),
    workoutTotals: reader.workoutTotals,
  };
}
