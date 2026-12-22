import type { components } from '@/api/schema';

import type { HcRecordType } from './catalog';
import type {
  AnyRecord,
  BloodGlucoseRecord,
  BloodPressureRecord,
  BodyFatRecord,
  CaloriesRecord,
  ExerciseRecord,
  HcMetadata,
  HeartRateRecord,
  HrvRecord,
  LeanBodyMassRecord,
  NutritionRecord,
  OxygenSaturationRecord,
  RespiratoryRateRecord,
  RestingHeartRateRecord,
  SleepRecord,
  StepsRecord,
  Vo2MaxRecord,
  WeightRecord,
  WorkoutTotals,
  ZoneOffset,
} from './records';
import { withOffset } from './time';

type SchemaSample = components['schemas']['Sample'];
type Required = 'type' | 'external_id' | 'start';

/**
 * One sample for POST /api/v1/ingest. The generated type lists every field as present, because
 * the server fills in defaults; the app sends only the ones that apply.
 */
export type Sample = Pick<SchemaSample, Required> & Partial<Omit<SchemaSample, Required>>;

/**
 * Heart rate is used only for the overnight lowest and average, so dense series (a watch can
 * record one a second) are cut to one value per 5 minutes: the mean of the samples in each
 * 5 minute slot of the clock.
 */
export const HEART_RATE_SLOT_MS = 5 * 60 * 1000;

/** Health Connect ExerciseType numbers, as the workout's activity. */
const EXERCISE_TYPES: Record<number, string> = {
  0: 'other_workout',
  1: 'back_extension',
  2: 'badminton',
  3: 'barbell_shoulder_press',
  4: 'baseball',
  5: 'basketball',
  6: 'bench_press',
  7: 'bench_sit_up',
  8: 'biking',
  9: 'biking_stationary',
  10: 'boot_camp',
  11: 'boxing',
  12: 'burpee',
  13: 'calisthenics',
  14: 'cricket',
  15: 'crunch',
  16: 'dancing',
  17: 'deadlift',
  18: 'dumbbell_curl_left_arm',
  19: 'dumbbell_curl_right_arm',
  20: 'dumbbell_front_raise',
  21: 'dumbbell_lateral_raise',
  22: 'dumbbell_triceps_extension_left_arm',
  23: 'dumbbell_triceps_extension_right_arm',
  24: 'dumbbell_triceps_extension_two_arm',
  25: 'elliptical',
  26: 'exercise_class',
  27: 'fencing',
  28: 'football_american',
  29: 'football_australian',
  30: 'forward_twist',
  31: 'frisbee_disc',
  32: 'golf',
  33: 'guided_breathing',
  34: 'gymnastics',
  35: 'handball',
  36: 'high_intensity_interval_training',
  37: 'hiking',
  38: 'ice_hockey',
  39: 'ice_skating',
  40: 'jumping_jack',
  41: 'jump_rope',
  42: 'lat_pull_down',
  43: 'lunge',
  44: 'martial_arts',
  46: 'paddling',
  47: 'paragliding',
  48: 'pilates',
  49: 'plank',
  50: 'racquetball',
  51: 'rock_climbing',
  52: 'roller_hockey',
  53: 'rowing',
  54: 'rowing_machine',
  55: 'rugby',
  56: 'running',
  57: 'running_treadmill',
  58: 'sailing',
  59: 'scuba_diving',
  60: 'skating',
  61: 'skiing',
  62: 'snowboarding',
  63: 'snowshoeing',
  64: 'soccer',
  65: 'softball',
  66: 'squash',
  67: 'squat',
  68: 'stair_climbing',
  69: 'stair_climbing_machine',
  70: 'strength_training',
  71: 'stretching',
  72: 'surfing',
  73: 'swimming_open_water',
  74: 'swimming_pool',
  75: 'table_tennis',
  76: 'tennis',
  77: 'upper_twist',
  78: 'volleyball',
  79: 'walking',
  80: 'water_polo',
  81: 'weightlifting',
  82: 'wheelchair',
  83: 'yoga',
};

/** Health Connect SleepStageType numbers, as the stages POST /ingest takes. Unknown is left out. */
const SLEEP_STAGES: Record<number, string> = {
  1: 'awake',
  2: 'asleep',
  3: 'out_of_bed',
  4: 'light',
  5: 'deep',
  6: 'rem',
};

const MAX_TEXT = 128;
const MAX_STAGES = 500;

function clip(text: string | null | undefined, max = MAX_TEXT): string {
  return (text ?? '').trim().slice(0, max);
}

function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function round(value: number, digits = 3): number {
  const f = 10 ** digits;
  return Math.round(value * f) / f;
}

/** The record's id, or null when Health Connect gave none (such a record is skipped). */
function recordId(meta: HcMetadata | undefined): string | null {
  const id = meta?.id;
  return typeof id === 'string' && id ? id : null;
}

/** source_app and device: the app that wrote the record and the device it came from. */
function origin(meta: HcMetadata | undefined): Pick<Sample, 'source_app' | 'device'> {
  const device = meta?.device;
  const parts = [device?.manufacturer, device?.model].filter(
    (p): p is string => typeof p === 'string' && p.trim() !== '',
  );
  return { source_app: clip(meta?.dataOrigin), device: clip(parts.join(' ')) };
}

type Instant = { time: string; zoneOffset?: ZoneOffset; metadata?: HcMetadata };
type Interval = {
  startTime: string;
  endTime: string;
  startZoneOffset?: ZoneOffset;
  endZoneOffset?: ZoneOffset;
  metadata?: HcMetadata;
};

function instantSample(
  type: string,
  record: Instant,
  value: number | null | undefined,
  unit: string,
): Sample | null {
  const id = recordId(record.metadata);
  if (!id || !finite(value)) return null;
  return {
    type,
    external_id: id,
    start: withOffset(record.time, record.zoneOffset),
    value: round(value),
    unit,
    ...origin(record.metadata),
  };
}

function intervalTimes(record: Interval): { start: string; end: string } {
  return {
    start: withOffset(record.startTime, record.startZoneOffset),
    end: withOffset(record.endTime, record.endZoneOffset ?? record.startZoneOffset),
  };
}

function intervalSample(
  type: string,
  record: Interval,
  value: number | null | undefined,
  unit: string,
): Sample | null {
  const id = recordId(record.metadata);
  if (!id || !finite(value)) return null;
  return {
    type,
    external_id: id,
    ...intervalTimes(record),
    value: round(value),
    unit,
    ...origin(record.metadata),
  };
}

const one = (s: Sample | null): Sample[] => (s ? [s] : []);

export function mapSteps(r: StepsRecord): Sample[] {
  return one(intervalSample('steps', r, r.count, 'count'));
}

export function mapActiveCalories(r: CaloriesRecord): Sample[] {
  return one(intervalSample('active_energy', r, r.energy?.inKilocalories, 'kcal'));
}

/** One sample per 5 minute slot: the mean, with an id made of the record's id and the slot. */
export function mapHeartRate(r: HeartRateRecord, slotMs = HEART_RATE_SLOT_MS): Sample[] {
  const id = recordId(r.metadata);
  if (!id) return [];
  const slots = new Map<number, { sum: number; n: number }>();
  for (const s of r.samples ?? []) {
    const ms = Date.parse(s.time);
    if (Number.isNaN(ms) || !finite(s.beatsPerMinute)) continue;
    const slot = Math.floor(ms / slotMs) * slotMs;
    const acc = slots.get(slot) ?? { sum: 0, n: 0 };
    acc.sum += s.beatsPerMinute;
    acc.n += 1;
    slots.set(slot, acc);
  }
  const from = origin(r.metadata);
  return [...slots.entries()]
    .sort(([a], [b]) => a - b)
    .map(([slot, { sum, n }]) => ({
      type: 'heart_rate',
      external_id: `${id}:${slot / 1000}`,
      // The middle of the slot, so the value sits among the samples it stands for.
      start: withOffset(slot + slotMs / 2, r.startZoneOffset),
      value: round(sum / n, 1),
      unit: 'bpm',
      ...from,
    }));
}

export function mapRestingHeartRate(r: RestingHeartRateRecord): Sample[] {
  return one(instantSample('resting_heart_rate', r, r.beatsPerMinute, 'bpm'));
}

/** Health Connect's heart rate variability is RMSSD, Apple's is SDNN. They are kept apart. */
export function mapHrv(r: HrvRecord): Sample[] {
  const type = r.measure === 'sdnn' ? 'hrv_sdnn' : 'hrv_rmssd';
  return one(instantSample(type, r, r.heartRateVariabilityMillis, 'ms'));
}

export function mapSleep(r: SleepRecord): Sample[] {
  const id = recordId(r.metadata);
  if (!id) return [];
  const offset = r.startZoneOffset;
  const stages = (r.stages ?? [])
    .filter((s) => SLEEP_STAGES[s.stage] !== undefined)
    .sort((a, b) => Date.parse(a.startTime) - Date.parse(b.startTime))
    .slice(0, MAX_STAGES)
    .map((s) => ({
      stage: SLEEP_STAGES[s.stage] as string,
      start: withOffset(s.startTime, offset),
      end: withOffset(s.endTime, offset),
    }));
  return [
    {
      type: 'sleep',
      external_id: id,
      ...intervalTimes(r),
      // Without stages the server counts the whole session as sleep.
      stages: stages.length ? stages : null,
      ...origin(r.metadata),
    },
  ];
}

export function exerciseName(exerciseType: number): string {
  return EXERCISE_TYPES[exerciseType] ?? 'other_workout';
}

export function mapExercise(r: ExerciseRecord, given: WorkoutTotals = {}): Sample[] {
  const totals = r.totals ?? given;
  const id = recordId(r.metadata);
  if (!id) return [];
  const values: Record<string, number> = {};
  const units: Record<string, string> = {};
  if (finite(totals.energyKcal) && totals.energyKcal > 0) {
    values.energy = round(totals.energyKcal, 1);
    units.energy = 'kcal';
  }
  if (finite(totals.distanceMeters) && totals.distanceMeters > 0) {
    values.distance = round(totals.distanceMeters / 1000, 3);
    units.distance = 'km';
  }
  const hasValues = Object.keys(values).length > 0;
  return [
    {
      type: 'workout',
      external_id: id,
      ...intervalTimes(r),
      activity: r.activity ?? exerciseName(r.exerciseType),
      values: hasValues ? values : null,
      units: hasValues ? units : null,
      ...origin(r.metadata),
    },
  ];
}

export function mapWeight(r: WeightRecord): Sample[] {
  return one(instantSample('weight', r, r.weight?.inKilograms, 'kg'));
}

export function mapBodyFat(r: BodyFatRecord): Sample[] {
  return one(instantSample('body_fat', r, r.percentage, '%'));
}

export function mapLeanBodyMass(r: LeanBodyMassRecord): Sample[] {
  return one(instantSample('lean_mass', r, r.mass?.inKilograms, 'kg'));
}

export function mapBloodPressure(r: BloodPressureRecord): Sample[] {
  const id = recordId(r.metadata);
  const systolic = r.systolic?.inMillimetersOfMercury;
  const diastolic = r.diastolic?.inMillimetersOfMercury;
  if (!id || !finite(systolic) || !finite(diastolic)) return [];
  return [
    {
      type: 'blood_pressure',
      external_id: id,
      start: withOffset(r.time, r.zoneOffset),
      values: { systolic: round(systolic, 1), diastolic: round(diastolic, 1) },
      unit: 'mmHg',
      ...origin(r.metadata),
    },
  ];
}

export function mapBloodGlucose(r: BloodGlucoseRecord): Sample[] {
  const mgdl = r.level?.inMilligramsPerDeciliter;
  if (finite(mgdl)) return one(instantSample('glucose', r, mgdl, 'mg/dL'));
  return one(instantSample('glucose', r, r.level?.inMillimolesPerLiter, 'mmol/L'));
}

export function mapOxygenSaturation(r: OxygenSaturationRecord): Sample[] {
  return one(instantSample('spo2', r, r.percentage, '%'));
}

export function mapRespiratoryRate(r: RespiratoryRateRecord): Sample[] {
  return one(instantSample('respiratory_rate', r, r.rate, '/min'));
}

export function mapVo2Max(r: Vo2MaxRecord): Sample[] {
  return one(instantSample('vo2max', r, r.vo2MillilitersPerMinuteKilogram, 'mL/kg/min'));
}

export function mapNutrition(r: NutritionRecord): Sample[] {
  const id = recordId(r.metadata);
  if (!id) return [];
  const values: Record<string, number> = {};
  const units: Record<string, string> = {};
  const add = (key: string, value: number | undefined, unit: string) => {
    if (finite(value)) {
      values[key] = round(value, 2);
      units[key] = unit;
    }
  };
  add('energy', r.energy?.inKilocalories, 'kcal');
  add('carbohydrate', r.totalCarbohydrate?.inGrams, 'g');
  add('protein', r.protein?.inGrams, 'g');
  add('fat', r.totalFat?.inGrams, 'g');
  if (!Object.keys(values).length) return [];
  return [
    {
      type: 'nutrition',
      external_id: id,
      ...intervalTimes(r),
      values,
      units,
      ...origin(r.metadata),
    },
  ];
}

/**
 * Turn one Health Connect record into ingest samples. Distance and total calories are never sent
 * on their own (the server has no type for them); they fill in workouts through WorkoutTotals.
 * A record that is missing what its type needs gives no sample rather than a bad one.
 */
export function mapRecord(
  recordType: HcRecordType,
  record: AnyRecord,
  totals?: WorkoutTotals,
): Sample[] {
  const r = record as never;
  try {
    switch (recordType) {
      case 'Steps':
        return mapSteps(r);
      case 'ActiveCaloriesBurned':
        return mapActiveCalories(r);
      case 'HeartRate':
        return mapHeartRate(r);
      case 'RestingHeartRate':
        return mapRestingHeartRate(r);
      case 'HeartRateVariabilityRmssd':
        return mapHrv(r);
      case 'SleepSession':
        return mapSleep(r);
      case 'ExerciseSession':
        return mapExercise(r, totals);
      case 'Weight':
        return mapWeight(r);
      case 'BodyFat':
        return mapBodyFat(r);
      case 'LeanBodyMass':
        return mapLeanBodyMass(r);
      case 'BloodPressure':
        return mapBloodPressure(r);
      case 'BloodGlucose':
        return mapBloodGlucose(r);
      case 'OxygenSaturation':
        return mapOxygenSaturation(r);
      case 'RespiratoryRate':
        return mapRespiratoryRate(r);
      case 'Vo2Max':
        return mapVo2Max(r);
      case 'Nutrition':
        return mapNutrition(r);
      case 'Distance':
      case 'TotalCaloriesBurned':
        return [];
    }
  } catch {
    // A record with a time that cannot be read. Skip it rather than stop the sync.
    return [];
  }
  return [];
}
