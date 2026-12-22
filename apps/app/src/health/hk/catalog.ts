/**
 * The Apple Health (HealthKit) types healthsync reads, each tied to the Health Connect record type
 * it feeds so the engine, the mapper and the explanation screen stay shared. Read access only.
 * This file names the library's identifiers as plain strings and never imports it.
 */
import { HC_DATA_TYPES } from '../catalog';
import type { HcRecordType } from '../catalog';

export type HkKind = 'quantity' | 'category' | 'correlation' | 'workout';

export type HkReadType = {
  /** The engine's type this feeds. */
  recordType: HcRecordType;
  kind: HkKind;
  /** Identifiers queried. */
  query: string[];
  /** Identifiers in requestAuthorization toRead. A correlation is never among them. */
  permissions: string[];
  /** The unit passed to quantity queries, for a type with one quantity. */
  unit?: string;
  /** The unit for each identifier, for a type with several (Nutrition). */
  units?: Record<string, string>;
  label: string;
  reason: string;
  sent: boolean;
};

const q = (name: string) => `HKQuantityTypeIdentifier${name}`;

/** The plain-text parts of an entry, taken from the Health Connect list so the two never drift. */
function words(recordType: HcRecordType): Pick<HkReadType, 'label' | 'reason' | 'sent'> {
  const hc = HC_DATA_TYPES.find((t) => t.recordType === recordType);
  if (!hc) throw new Error(`No Health Connect entry for ${recordType}`);
  return { label: hc.label, reason: hc.reason, sent: hc.sent };
}

function quantity(recordType: HcRecordType, name: string, unit: string): HkReadType {
  return {
    recordType,
    kind: 'quantity',
    query: [q(name)],
    permissions: [q(name)],
    unit,
    ...words(recordType),
  };
}

const NUTRITION_UNITS: Record<string, string> = {
  [q('DietaryEnergyConsumed')]: 'kcal',
  [q('DietaryCarbohydrates')]: 'g',
  [q('DietaryProtein')]: 'g',
  [q('DietaryFatTotal')]: 'g',
};

export const HK_READ_TYPES: readonly HkReadType[] = [
  quantity('Steps', 'StepCount', 'count'),
  {
    recordType: 'Distance',
    kind: 'quantity',
    query: [],
    permissions: [q('DistanceWalkingRunning'), q('DistanceCycling'), q('DistanceSwimming')],
    ...words('Distance'),
    reason: 'The distance of each workout.',
  },
  quantity('ActiveCaloriesBurned', 'ActiveEnergyBurned', 'kcal'),
  quantity('HeartRate', 'HeartRate', 'count/min'),
  quantity('RestingHeartRate', 'RestingHeartRate', 'count/min'),
  {
    ...quantity('HeartRateVariabilityRmssd', 'HeartRateVariabilitySDNN', 'ms'),
    reason: 'Heart rate variability (SDNN, as Apple measures it) trends, a recovery measure.',
  },
  {
    recordType: 'SleepSession',
    kind: 'category',
    query: ['HKCategoryTypeIdentifierSleepAnalysis'],
    permissions: ['HKCategoryTypeIdentifierSleepAnalysis'],
    ...words('SleepSession'),
  },
  {
    recordType: 'ExerciseSession',
    kind: 'workout',
    query: ['HKWorkoutTypeIdentifier'],
    permissions: ['HKWorkoutTypeIdentifier'],
    ...words('ExerciseSession'),
  },
  quantity('Weight', 'BodyMass', 'kg'),
  quantity('BodyFat', 'BodyFatPercentage', '%'),
  quantity('LeanBodyMass', 'LeanBodyMass', 'kg'),
  {
    recordType: 'BloodPressure',
    kind: 'correlation',
    query: ['HKCorrelationTypeIdentifierBloodPressure'],
    // HealthKit refuses to authorize a correlation, so the two parts are asked for.
    permissions: [q('BloodPressureSystolic'), q('BloodPressureDiastolic')],
    ...words('BloodPressure'),
  },
  quantity('BloodGlucose', 'BloodGlucose', 'mg/dL'),
  quantity('OxygenSaturation', 'OxygenSaturation', '%'),
  quantity('RespiratoryRate', 'RespiratoryRate', 'count/min'),
  quantity('Vo2Max', 'VO2Max', 'ml/(kg*min)'),
  {
    recordType: 'Nutrition',
    kind: 'quantity',
    query: Object.keys(NUTRITION_UNITS),
    permissions: Object.keys(NUTRITION_UNITS),
    units: NUTRITION_UNITS,
    ...words('Nutrition'),
  },
];

const unique = (ids: string[]) => [...new Set(ids)];

/** Every identifier the app asks to read, once each. */
export const HK_PERMISSIONS: readonly string[] = unique(
  HK_READ_TYPES.flatMap((t) => t.permissions),
);

/** The identifiers of types that are sent, for background delivery. */
export const HK_BACKGROUND_TYPES: readonly string[] = unique(
  HK_READ_TYPES.filter((t) => t.sent).flatMap((t) => t.permissions),
);
