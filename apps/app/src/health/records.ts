/**
 * The shapes of Health Connect records as react-native-health-connect returns them, reduced to the
 * fields healthsync uses. Times are UTC instants (ending in Z); the zone offset where the record
 * was made comes separately, as zoneOffset or startZoneOffset and endZoneOffset. Every field is
 * treated as possibly missing, because the records come from many other apps.
 */

export type ZoneOffset = { id?: string; totalSeconds: number } | null | undefined;

export type HcMetadata = {
  id?: string;
  dataOrigin?: string;
  lastModifiedTime?: string;
  device?: { manufacturer?: string | null; model?: string | null; type?: number } | null;
};

type Base = { metadata?: HcMetadata };
type Instant = Base & { time: string; zoneOffset?: ZoneOffset };
type Interval = Base & {
  startTime: string;
  endTime: string;
  startZoneOffset?: ZoneOffset;
  endZoneOffset?: ZoneOffset;
};

export type EnergyValue = { inKilocalories?: number };
export type MassValue = { inKilograms?: number; inGrams?: number };
export type LengthValue = { inMeters?: number; inKilometers?: number };

export type StepsRecord = Interval & { count: number };
export type DistanceRecord = Interval & { distance: LengthValue };
export type CaloriesRecord = Interval & { energy: EnergyValue };
export type HeartRateRecord = Interval & {
  samples: { time: string; beatsPerMinute: number }[];
};
export type RestingHeartRateRecord = Instant & { beatsPerMinute: number };
export type HrvRecord = Instant & {
  heartRateVariabilityMillis: number;
  /** rmssd (Health Connect, the default) or sdnn (Apple Health). */
  measure?: 'rmssd' | 'sdnn';
};
export type SleepRecord = Interval & {
  stages?: { startTime: string; endTime: string; stage: number }[];
};
export type ExerciseRecord = Interval & {
  exerciseType: number;
  title?: string;
  /** The workout's name when the source has its own list, used instead of exerciseType's. */
  activity?: string;
  /** Distance and energy the record carries itself, so the reader need not add them up. */
  totals?: WorkoutTotals;
};
export type WeightRecord = Instant & { weight: MassValue };
export type BodyFatRecord = Instant & { percentage: number };
export type LeanBodyMassRecord = Instant & { mass: MassValue };
export type BloodPressureRecord = Instant & {
  systolic: { inMillimetersOfMercury?: number };
  diastolic: { inMillimetersOfMercury?: number };
};
export type BloodGlucoseRecord = Instant & {
  level: { inMilligramsPerDeciliter?: number; inMillimolesPerLiter?: number };
};
export type OxygenSaturationRecord = Instant & { percentage: number };
export type RespiratoryRateRecord = Instant & { rate: number };
export type Vo2MaxRecord = Instant & { vo2MillilitersPerMinuteKilogram: number };
export type NutritionRecord = Interval & {
  energy?: EnergyValue;
  totalCarbohydrate?: MassValue;
  protein?: MassValue;
  totalFat?: MassValue;
  name?: string;
};

export type AnyRecord = Partial<Instant & Interval> & Record<string, unknown>;

/** A workout's distance and energy, from the Distance and calories records during it. */
export type WorkoutTotals = { distanceMeters?: number | null; energyKcal?: number | null };
