/**
 * Turn Apple Health samples (what the HealthKit library's queries return, or their toJSON) into the
 * records mapping.ts already maps for Health Connect. Pure: no library import, no I/O. A sample in
 * a unit other than the one asked for is dropped, because converting it here would hide a mistake
 * in the query. HealthKit percentages arrive as 0 to 1 and leave as 0 to 100.
 */
import type { HcRecordType } from '../catalog';
import { HEART_RATE_SLOT_MS } from '../mapping';
import type { AnyRecord, HcMetadata, ZoneOffset } from '../records';
import { zoneOffsetAt } from '../time';
import { HK_READ_TYPES } from './catalog';

export type HkSample = {
  uuid: string;
  startDate: Date | string;
  endDate: Date | string;
  sourceRevision?: { source?: { bundleIdentifier?: string; name?: string } };
  device?: { manufacturer?: string; model?: string; name?: string } | null;
  metadata?: Record<string, unknown>;
};
export type HkQuantity = HkSample & { quantityType: string; quantity: number; unit: string };
export type HkCategory = HkSample & { categoryType: string; value: number };
export type HkCorrelation = HkSample & { objects: readonly (HkQuantity | HkCategory)[] };
export type HkWorkout = HkSample & {
  workoutActivityType: number;
  totalEnergyBurned?: { unit: string; quantity: number };
  totalDistance?: { unit: string; quantity: number };
};

/** Sleep samples closer together than this are one night. */
export const SLEEP_GAP_MS = 30 * 60 * 1000;

const iso = (ms: number) => new Date(ms).toISOString();
const startOf = (s: HkSample) => new Date(s.startDate).getTime();
const endOf = (s: HkSample) => new Date(s.endDate).getTime();
const bundleOf = (s: HkSample) => s.sourceRevision?.source?.bundleIdentifier;
const zoneOf = (s: HkSample): string | undefined => {
  const zone = s.metadata?.HKTimeZone;
  return typeof zone === 'string' ? zone : undefined;
};
const offsetAt = (s: HkSample, ms: number): ZoneOffset => zoneOffsetAt(zoneOf(s), ms);

function metadata(s: HkSample, id: string = s.uuid): HcMetadata {
  return {
    id,
    dataOrigin: bundleOf(s),
    device: s.device ? { manufacturer: s.device.manufacturer, model: s.device.model } : null,
  };
}

function instant(s: HkSample): AnyRecord {
  const ms = startOf(s);
  return { metadata: metadata(s), time: iso(ms), zoneOffset: offsetAt(s, ms) };
}

function interval(s: HkSample): AnyRecord {
  const start = startOf(s);
  const end = endOf(s);
  return {
    metadata: metadata(s),
    startTime: iso(start),
    endTime: iso(end),
    startZoneOffset: offsetAt(s, start),
    endZoneOffset: offsetAt(s, end),
  };
}

function expectedUnit(type: HcRecordType): string | undefined {
  return HK_READ_TYPES.find((t) => t.recordType === type)?.unit;
}

const finite = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);

type Build = (s: HkQuantity) => AnyRecord;
const QUANTITY: Partial<Record<HcRecordType, Build>> = {
  Steps: (s) => ({ ...interval(s), count: s.quantity }),
  ActiveCaloriesBurned: (s) => ({ ...interval(s), energy: { inKilocalories: s.quantity } }),
  RestingHeartRate: (s) => ({ ...instant(s), beatsPerMinute: s.quantity }),
  HeartRateVariabilityRmssd: (s) => ({
    ...instant(s),
    heartRateVariabilityMillis: s.quantity,
    measure: 'sdnn',
  }),
  Weight: (s) => ({ ...instant(s), weight: { inKilograms: s.quantity } }),
  BodyFat: (s) => ({ ...instant(s), percentage: s.quantity * 100 }),
  LeanBodyMass: (s) => ({ ...instant(s), mass: { inKilograms: s.quantity } }),
  BloodGlucose: (s) => ({
    ...instant(s),
    level:
      s.unit === 'mmol/L'
        ? { inMillimolesPerLiter: s.quantity }
        : { inMilligramsPerDeciliter: s.quantity },
  }),
  OxygenSaturation: (s) => ({ ...instant(s), percentage: s.quantity * 100 }),
  RespiratoryRate: (s) => ({ ...instant(s), rate: s.quantity }),
  Vo2Max: (s) => ({ ...instant(s), vo2MillilitersPerMinuteKilogram: s.quantity }),
};

/** One record per sample, for the types that map one to one (not heart rate, sleep or nutrition). */
export function quantityRecords(type: HcRecordType, samples: readonly HkQuantity[]): AnyRecord[] {
  const build = QUANTITY[type];
  const unit = expectedUnit(type);
  if (!build || !unit) return [];
  return samples
    .filter((s) => finite(s.quantity))
    .filter((s) => s.unit === unit || (type === 'BloodGlucose' && s.unit === 'mmol/L'))
    .map(build);
}

/** One heart rate record per source and clock slot, its samples the slot's readings. */
export function heartRateRecords(
  samples: readonly HkQuantity[],
  slotMs: number = HEART_RATE_SLOT_MS,
): AnyRecord[] {
  const unit = expectedUnit('HeartRate');
  const slots = new Map<string, { first: HkQuantity; slot: number; readings: HkQuantity[] }>();
  for (const s of samples) {
    if (s.unit !== unit || !finite(s.quantity)) continue;
    const ms = startOf(s);
    if (Number.isNaN(ms)) continue;
    const slot = Math.floor(ms / slotMs) * slotMs;
    const key = `${bundleOf(s) ?? ''}|${slot}`;
    const entry = slots.get(key) ?? { first: s, slot, readings: [] };
    entry.readings.push(s);
    slots.set(key, entry);
  }
  return [...slots.values()]
    .sort((a, b) => a.slot - b.slot)
    .map(({ first, slot, readings }) => ({
      metadata: metadata(first, `hr:${bundleOf(first) ?? 'unknown'}:${slot / 1000}`),
      startTime: iso(slot),
      endTime: iso(slot + slotMs),
      startZoneOffset: offsetAt(first, slot),
      endZoneOffset: offsetAt(first, slot + slotMs),
      samples: readings.map((r) => ({ time: iso(startOf(r)), beatsPerMinute: r.quantity })),
    }));
}

const IN_BED = 0;
/** HealthKit sleep values to Health Connect stage numbers. */
const SLEEP_STAGE: Record<number, number> = { 1: 2, 2: 1, 3: 4, 4: 5, 5: 6 };

/**
 * Sleep sessions, one per source and night. A night is a run of samples with gaps of at most
 * SLEEP_GAP_MS. "In bed" samples are dropped from a night that has stages, and a night that is
 * only "in bed" is not sent as sleep.
 */
export function sleepRecords(samples: readonly HkCategory[]): AnyRecord[] {
  const bySource = new Map<string, HkCategory[]>();
  for (const s of samples) {
    if (s.value !== IN_BED && SLEEP_STAGE[s.value] === undefined) continue;
    if (Number.isNaN(startOf(s)) || Number.isNaN(endOf(s))) continue;
    const key = bundleOf(s) ?? '';
    bySource.set(key, [...(bySource.get(key) ?? []), s]);
  }
  const nights: HkCategory[][] = [];
  for (const group of bySource.values()) {
    group.sort((a, b) => startOf(a) - startOf(b));
    let current: HkCategory[] = [];
    let end = -Infinity;
    for (const s of group) {
      if (current.length && startOf(s) - end > SLEEP_GAP_MS) {
        nights.push(current);
        current = [];
        end = -Infinity;
      }
      current.push(s);
      end = Math.max(end, endOf(s));
    }
    if (current.length) nights.push(current);
  }
  return nights
    .map((night) => night.filter((s) => s.value !== IN_BED))
    .filter((night) => night.length > 0)
    .map((night) => {
      const first = night[0] as HkCategory;
      const last = night[night.length - 1] as HkCategory;
      const start = startOf(first);
      const end = Math.max(...night.map(endOf));
      return {
        metadata: metadata(first, `${first.uuid}:${last.uuid}`),
        startTime: iso(start),
        endTime: iso(end),
        startZoneOffset: offsetAt(first, start),
        endZoneOffset: offsetAt(last, end),
        stages: night.map((s) => ({
          startTime: iso(startOf(s)),
          endTime: iso(endOf(s)),
          stage: SLEEP_STAGE[s.value] as number,
        })),
      };
    })
    .sort((a, b) => Date.parse(a.startTime as string) - Date.parse(b.startTime as string));
}

/** One reading per correlation, from its systolic and diastolic parts in mmHg. */
export function bloodPressureRecords(correlations: readonly HkCorrelation[]): AnyRecord[] {
  const part = (c: HkCorrelation, name: string): number | undefined => {
    const found = c.objects.find(
      (o): o is HkQuantity => 'quantityType' in o && o.quantityType.endsWith(name),
    );
    if (!found || found.unit.toLowerCase() !== 'mmhg' || !finite(found.quantity)) return undefined;
    return found.quantity;
  };
  return correlations.flatMap((c) => {
    const systolic = part(c, 'BloodPressureSystolic');
    const diastolic = part(c, 'BloodPressureDiastolic');
    if (systolic === undefined || diastolic === undefined) return [];
    return [
      {
        ...instant(c),
        systolic: { inMillimetersOfMercury: systolic },
        diastolic: { inMillimetersOfMercury: diastolic },
      },
    ];
  });
}

const KJ_TO_KCAL = 0.239006;
const METERS: Record<string, number> = { m: 1, km: 1000, mi: 1609.344, yd: 0.9144 };

function kilocalories(value?: { unit: string; quantity: number }): number | undefined {
  if (!value || !finite(value.quantity)) return undefined;
  if (value.unit === 'kcal') return value.quantity;
  if (value.unit === 'kJ') return value.quantity * KJ_TO_KCAL;
  return undefined;
}

function meters(value?: { unit: string; quantity: number }): number | undefined {
  const factor = value ? METERS[value.unit] : undefined;
  return value && factor !== undefined && finite(value.quantity)
    ? value.quantity * factor
    : undefined;
}

/** HKWorkoutActivityType numbers, as the activity names healthsync stores. */
const ACTIVITY: Record<number, string> = {
  37: 'running',
  52: 'walking',
  13: 'biking',
  46: 'swimming',
  24: 'hiking',
  57: 'yoga',
  50: 'strength_training',
  20: 'strength_training',
  63: 'high_intensity_interval_training',
  35: 'rowing',
  16: 'elliptical',
  44: 'stair_climbing',
  68: 'stair_climbing',
  14: 'dancing',
  77: 'dancing',
  78: 'dancing',
  66: 'pilates',
  48: 'tennis',
  41: 'soccer',
  6: 'basketball',
  21: 'golf',
  8: 'boxing',
  28: 'martial_arts',
  61: 'skiing',
  67: 'snowboarding',
  64: 'jump_rope',
  79: 'pickleball',
};

export function workoutActivity(type: number): string {
  return ACTIVITY[type] ?? 'other_workout';
}

/** Workouts with their own energy and distance, so no other query is needed to fill them in. */
export function workoutRecords(workouts: readonly HkWorkout[]): AnyRecord[] {
  return workouts.map((w) => ({
    ...interval(w),
    // Unused, because activity names the workout.
    exerciseType: 0,
    activity: workoutActivity(w.workoutActivityType),
    totals: {
      energyKcal: kilocalories(w.totalEnergyBurned),
      distanceMeters: meters(w.totalDistance),
    },
  }));
}

/** Identifier suffix, the unit it must come in, and where it goes, in id order. */
const NUTRIENTS: { id: string; unit: string; put: (r: AnyRecord, v: number) => void }[] = [
  {
    id: 'DietaryEnergyConsumed',
    unit: 'kcal',
    put: (r, v) => (r.energy = { inKilocalories: v }),
  },
  {
    id: 'DietaryCarbohydrates',
    unit: 'g',
    put: (r, v) => (r.totalCarbohydrate = { inGrams: v }),
  },
  { id: 'DietaryProtein', unit: 'g', put: (r, v) => (r.protein = { inGrams: v }) },
  { id: 'DietaryFatTotal', unit: 'g', put: (r, v) => (r.totalFat = { inGrams: v }) },
];

/** Dietary samples written together (same source, start and end) are one meal. */
export function nutritionRecords(samples: readonly HkQuantity[]): AnyRecord[] {
  const groups = new Map<string, HkQuantity[]>();
  for (const s of samples) {
    const nutrient = NUTRIENTS.find((n) => s.quantityType.endsWith(n.id));
    if (!nutrient || s.unit !== nutrient.unit || !finite(s.quantity)) continue;
    const key = `${bundleOf(s) ?? ''}|${startOf(s)}|${endOf(s)}`;
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  const records: AnyRecord[] = [];
  for (const group of groups.values()) {
    const record: AnyRecord = {};
    let lead: HkQuantity | undefined;
    for (const n of NUTRIENTS) {
      const s = group.find((g) => g.quantityType.endsWith(n.id));
      if (!s) continue;
      lead ??= s;
      n.put(record, s.quantity);
    }
    if (!lead) continue;
    records.push({ ...interval(lead), ...record });
  }
  return records.sort(
    (a, b) => Date.parse(a.startTime as string) - Date.parse(b.startTime as string),
  );
}
