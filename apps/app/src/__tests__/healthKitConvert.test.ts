import { HC_DATA_TYPES } from '@/health/catalog';
import type { HcRecordType } from '@/health/catalog';
import { HK_BACKGROUND_TYPES, HK_PERMISSIONS, HK_READ_TYPES } from '@/health/hk/catalog';
import {
  bloodPressureRecords,
  heartRateRecords,
  nutritionRecords,
  quantityRecords,
  sleepRecords,
  workoutActivity,
  workoutRecords,
} from '@/health/hk/convert';
import type { HkCategory, HkCorrelation, HkQuantity, HkWorkout } from '@/health/hk/convert';
import { mapRecord } from '@/health/mapping';

// Made-up samples in the shapes the HealthKit library returns.
const WATCH = {
  sourceRevision: { source: { bundleIdentifier: 'com.example.app', name: 'Example' } },
  device: { manufacturer: 'Example Inc.', model: 'Watch' },
};
const PHONE = {
  sourceRevision: { source: { bundleIdentifier: 'com.example.phone', name: 'Phone' } },
  device: { manufacturer: 'Example Inc.', model: 'Phone' },
};
const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const NY = { HKTimeZone: 'America/New_York' };
const T0 = Date.parse('2026-12-05T14:00:00Z');
const min = (m: number) => new Date(T0 + m * 60_000);

function quantity(
  n: number,
  quantityType: string,
  value: number,
  unit: string,
  extra: Partial<HkQuantity> = {},
): HkQuantity {
  return {
    uuid: uuid(n),
    quantityType: `HKQuantityTypeIdentifier${quantityType}`,
    quantity: value,
    unit,
    startDate: min(0),
    endDate: min(0),
    metadata: NY,
    ...WATCH,
    ...extra,
  };
}

function stage(n: number, value: number, from: number, to: number, who = WATCH): HkCategory {
  return {
    uuid: uuid(n),
    categoryType: 'HKCategoryTypeIdentifierSleepAnalysis',
    value,
    startDate: min(from),
    endDate: min(to),
    metadata: NY,
    ...who,
  };
}

const samples = (type: HcRecordType, input: HkQuantity[]) =>
  quantityRecords(type, input).flatMap((r) => mapRecord(type, r));

describe('quantity records', () => {
  it('maps steps with the offset of the zone it was recorded in', () => {
    const s = quantity(1, 'StepCount', 812, 'count', { endDate: min(10) });
    expect(samples('Steps', [s])).toEqual([
      expect.objectContaining({
        type: 'steps',
        value: 812,
        unit: 'count',
        start: '2026-12-05T09:00:00-05:00',
        end: '2026-12-05T09:10:00-05:00',
        source_app: 'com.example.app',
        device: 'Example Inc. Watch',
        external_id: uuid(1),
      }),
    ]);
  });

  it('percent types arrive as 0 to 100', () => {
    expect(samples('BodyFat', [quantity(2, 'BodyFatPercentage', 0.21, '%')])).toEqual([
      expect.objectContaining({ type: 'body_fat', value: 21, unit: '%' }),
    ]);
    expect(samples('OxygenSaturation', [quantity(3, 'OxygenSaturation', 0.97, '%')])).toEqual([
      expect.objectContaining({ type: 'spo2', value: 97 }),
    ]);
  });

  it('sends Apple HRV as hrv_sdnn', () => {
    const out = samples('HeartRateVariabilityRmssd', [
      quantity(4, 'HeartRateVariabilitySDNN', 48.2, 'ms'),
    ]);
    expect(out).toHaveLength(1);
    expect(out[0]).toMatchObject({ type: 'hrv_sdnn', value: 48.2, unit: 'ms' });
    expect(out[0]?.type).not.toBe('hrv_rmssd');
  });

  it.each([
    ['RestingHeartRate', 'RestingHeartRate', 58, 'count/min', 'resting_heart_rate', 58, 'bpm'],
    ['Weight', 'BodyMass', 70.5, 'kg', 'weight', 70.5, 'kg'],
    ['LeanBodyMass', 'LeanBodyMass', 55, 'kg', 'lean_mass', 55, 'kg'],
    ['BloodGlucose', 'BloodGlucose', 104, 'mg/dL', 'glucose', 104, 'mg/dL'],
    ['RespiratoryRate', 'RespiratoryRate', 14.5, 'count/min', 'respiratory_rate', 14.5, '/min'],
    ['Vo2Max', 'VO2Max', 44.2, 'ml/(kg*min)', 'vo2max', 44.2, 'mL/kg/min'],
    ['ActiveCaloriesBurned', 'ActiveEnergyBurned', 95, 'kcal', 'active_energy', 95, 'kcal'],
  ] as const)(
    'maps every quantity type to its ingest type and unit (%s)',
    (record, id, value, unit, type, expected, expectedUnit) => {
      const out = samples(record, [quantity(5, id, value, unit, { endDate: min(15) })]);
      expect(out).toHaveLength(1);
      expect(out[0]).toMatchObject({ type, value: expected, unit: expectedUnit });
      if (record === 'ActiveCaloriesBurned') expect(out[0]?.end).toBe('2026-12-05T09:15:00-05:00');
    },
  );

  it('trusts the unit the query asked for, whatever spelling HealthKit reports', () => {
    expect(samples('Vo2Max', [quantity(6, 'VO2Max', 44.2, 'mL/kg·min')])[0]).toMatchObject({
      type: 'vo2max',
      value: 44.2,
    });
    expect(
      samples('RespiratoryRate', [quantity(7, 'RespiratoryRate', 14, 'count/min')]),
    ).toHaveLength(1);
    expect(samples('Weight', [quantity(8, 'BodyMass', 70, 'kg')])).toHaveLength(1);
  });

  it('reads glucose as mmol/L when HealthKit spells the unit its own way', () => {
    expect(samples('BloodGlucose', [quantity(9, 'BloodGlucose', 5.6, 'mmol/L')])[0]).toMatchObject({
      unit: 'mmol/L',
      value: 5.6,
    });
    const odd = quantity(10, 'BloodGlucose', 5.6, 'mmol<180.15588000005408>/l');
    expect(samples('BloodGlucose', [odd])[0]).toMatchObject({ unit: 'mmol/L', value: 5.6 });
  });

  it('skips a sample with an unreadable date instead of stopping the batch', () => {
    const bad = quantity(11, 'StepCount', 5, 'count', { startDate: 'not a date' });
    const good = quantity(12, 'StepCount', 7, 'count');
    expect(samples('Steps', [bad, good]).map((x) => x.value)).toEqual([7]);
    expect(nutritionRecords([quantity(13, 'DietaryProtein', 5, 'g', { endDate: 'nope' })])).toEqual(
      [],
    );
  });

  it('falls back to the device offset when the sample names no zone', () => {
    const out = samples('Weight', [quantity(9, 'BodyMass', 70, 'kg', { metadata: {} })]);
    expect(out).toHaveLength(1);
    expect(Date.parse(out[0]?.start ?? '')).toBe(T0);
  });

  it('accepts ISO strings as well as dates', () => {
    const s = quantity(10, 'BodyMass', 70, 'kg', { startDate: '2026-12-05T14:00:00.000Z' });
    expect(samples('Weight', [s])[0]?.start).toBe('2026-12-05T09:00:00-05:00');
  });
});

describe('heart rate', () => {
  const hr = (n: number, bpm: number, at: number, who = WATCH) =>
    quantity(n, 'HeartRate', bpm, 'count/min', { startDate: min(at), endDate: min(at), ...who });

  it('keeps one heart rate per source and 5 minute slot', () => {
    // T0 is on a slot boundary (14:00 UTC).
    const input = [hr(1, 60, 0), hr(2, 70, 1), hr(3, 80, 2), hr(4, 90, 3, PHONE)];
    const records = heartRateRecords(input);
    const out = records.flatMap((r) => mapRecord('HeartRate', r));
    expect(out).toHaveLength(2);
    const watch = out.find((s) => s.source_app === 'com.example.app');
    const phone = out.find((s) => s.source_app === 'com.example.phone');
    expect(watch?.value).toBe(70);
    expect(phone?.value).toBe(90);
    expect(new Set(out.map((s) => s.external_id)).size).toBe(2);
    const again = heartRateRecords(input).flatMap((r) => mapRecord('HeartRate', r));
    expect(again.map((s) => s.external_id)).toEqual(out.map((s) => s.external_id));
  });

  it('puts readings in different slots in different records', () => {
    const out = heartRateRecords([hr(1, 60, 0), hr(2, 80, 6)]).flatMap((r) =>
      mapRecord('HeartRate', r),
    );
    expect(out.map((s) => s.value)).toEqual([60, 80]);
  });
});

describe('sleep', () => {
  const night = (who = WATCH, start = 0) => [
    stage(1, 3, start, start + 60, who),
    stage(2, 4, start + 60, start + 120, who),
    stage(3, 5, start + 120, start + 180, who),
    stage(4, 2, start + 180, start + 190, who),
  ];
  const stagesOf = (records: ReturnType<typeof sleepRecords>) =>
    records.flatMap((r) => mapRecord('SleepSession', r)).map((s) => s.stages?.map((x) => x.stage));

  it('groups stages per source', () => {
    const inBed = stage(9, 0, -30, 200, PHONE);
    const records = sleepRecords([inBed, ...night()]);
    expect(records).toHaveLength(1);
    const out = records.flatMap((r) => mapRecord('SleepSession', r));
    expect(out[0]?.stages?.map((s) => s.stage)).toEqual(['light', 'deep', 'rem', 'awake']);
    expect(out[0]?.source_app).toBe('com.example.app');
    expect(JSON.stringify(out)).not.toContain('in_bed');
  });

  it('keeps a second source that has real stages as its own session', () => {
    const records = sleepRecords([
      ...night(),
      stage(8, 1, 0, 200, PHONE),
      stage(9, 0, -30, 200, PHONE),
    ]);
    expect(records).toHaveLength(2);
    expect(stagesOf(records)).toContainEqual(['asleep']);
  });

  it('numbers a night by its first and last sample, whatever order they arrive in', () => {
    const out = sleepRecords([...night()].reverse());
    expect(out[0]?.metadata).toMatchObject({ id: `${uuid(1)}:${uuid(4)}` });
  });

  it('splits a night at a gap over 30 minutes', () => {
    const records = sleepRecords([
      ...night(WATCH, 0).slice(0, 2),
      ...night(WATCH, 120 + 45).slice(2),
    ]);
    // First run ends at minute 120, the second starts at minute 285 (a gap well over 30).
    expect(records).toHaveLength(2);
    const joined = sleepRecords([stage(1, 3, 0, 60), stage(2, 4, 90, 120)]);
    expect(joined).toHaveLength(1);
    const split = sleepRecords([stage(1, 3, 0, 60), stage(2, 4, 91, 120)]);
    expect(split).toHaveLength(2);
  });

  it('skips a night that is only in bed', () => {
    expect(sleepRecords([stage(1, 0, 0, 480, PHONE)])).toEqual([]);
  });

  it('drops unknown stage numbers', () => {
    const out = sleepRecords([stage(1, 4, 0, 60), stage(2, 99, 60, 120)]);
    expect(stagesOf(out)).toEqual([['deep']]);
  });
});

describe('blood pressure', () => {
  const correlation = (systolicUnit: string): HkCorrelation => ({
    uuid: uuid(50),
    startDate: min(0),
    endDate: min(0),
    metadata: NY,
    ...WATCH,
    objects: [
      quantity(51, 'BloodPressureSystolic', 118, systolicUnit),
      quantity(52, 'BloodPressureDiastolic', 76, 'mmHg'),
    ],
  });

  it('makes one blood pressure reading from a correlation', () => {
    const out = bloodPressureRecords([correlation('mmHg')]).flatMap((r) =>
      mapRecord('BloodPressure', r),
    );
    expect(out).toEqual([
      expect.objectContaining({
        type: 'blood_pressure',
        values: { systolic: 118, diastolic: 76 },
        unit: 'mmHg',
        external_id: uuid(50),
      }),
    ]);
  });

  it('is case-insensitive about the unit and skips other units', () => {
    expect(bloodPressureRecords([correlation('MMHG')])).toHaveLength(1);
    expect(bloodPressureRecords([correlation('furlong')])).toEqual([]);
  });

  it('converts kPa to mmHg', () => {
    const c = correlation('kPa');
    const kpa = {
      ...c,
      objects: [quantity(51, 'BloodPressureSystolic', 16, 'kPa'), c.objects[1] as HkQuantity],
    };
    const out = bloodPressureRecords([kpa]).flatMap((r) => mapRecord('BloodPressure', r));
    expect(out[0]?.values?.systolic).toBeCloseTo(120.0, 0);
  });

  it('skips a correlation with an unreadable date', () => {
    const bad = { ...correlation('mmHg'), startDate: 'not a date' };
    expect(bloodPressureRecords([bad, correlation('mmHg')])).toHaveLength(1);
  });

  it('skips a correlation missing one half', () => {
    const c = correlation('mmHg');
    expect(bloodPressureRecords([{ ...c, objects: c.objects.slice(0, 1) }])).toEqual([]);
  });
});

describe('workouts', () => {
  const workout = (extra: Partial<HkWorkout> = {}): HkWorkout => ({
    uuid: uuid(60),
    workoutActivityType: 37,
    startDate: min(0),
    endDate: min(45),
    metadata: NY,
    ...WATCH,
    ...extra,
  });
  const run = (w: HkWorkout) => workoutRecords([w]).flatMap((r) => mapRecord('ExerciseSession', r));

  it("carries a workout's own distance and energy", () => {
    const out = run(
      workout({
        totalEnergyBurned: { unit: 'kcal', quantity: 410 },
        totalDistance: { unit: 'm', quantity: 6200 },
      }),
    );
    expect(out).toEqual([
      expect.objectContaining({
        type: 'workout',
        activity: 'running',
        values: { energy: 410, distance: 6.2 },
        external_id: uuid(60),
      }),
    ]);
  });

  it("reads the distance as the library reports it, in 'meters'", () => {
    const out = run(workout({ totalDistance: { unit: 'meters', quantity: 6200 } }));
    expect(out[0]?.values).toEqual({ distance: 6.2 });
  });

  it('converts kJ, km, mi and yd', () => {
    const kj = run(
      workout({
        totalEnergyBurned: { unit: 'kJ', quantity: 1000 },
        totalDistance: { unit: 'mi', quantity: 3 },
      }),
    );
    expect(kj[0]?.values?.energy).toBeCloseTo(239, 0);
    expect(kj[0]?.values?.distance).toBeCloseTo(4.828, 3);
    const km = run(workout({ totalDistance: { unit: 'km', quantity: 5 } }));
    expect(km[0]?.values?.distance).toBe(5);
    const yd = run(workout({ totalDistance: { unit: 'yd', quantity: 1000 } }));
    expect(yd[0]?.values?.distance).toBeCloseTo(0.914, 3);
  });

  it('skips a workout with an unreadable date', () => {
    expect(workoutRecords([workout({ startDate: 'not a date' }), workout()])).toHaveLength(1);
  });

  it('names activities and falls back to other_workout', () => {
    expect(run(workout({ workoutActivityType: 3000 }))[0]?.activity).toBe('other_workout');
    expect(workoutActivity(52)).toBe('walking');
    expect(workoutActivity(20)).toBe('strength_training');
    expect(workoutActivity(50)).toBe('strength_training');
    expect(workoutActivity(78)).toBe('dancing');
    expect(workoutActivity(79)).toBe('pickleball');
  });

  it('sends a workout with no totals and ignores a unit it does not know', () => {
    const out = run(workout({ totalDistance: { unit: 'furlong', quantity: 5 } }));
    expect(out).toHaveLength(1);
    expect(out[0]?.values ?? null).toBeNull();
  });
});

describe('nutrition', () => {
  const dietary = (n: number, id: string, value: number, unit: string, at = 0) =>
    quantity(n, id, value, unit, { startDate: min(at), endDate: min(at) });

  it('joins dietary samples recorded together into one nutrition record', () => {
    const input = [
      dietary(1, 'DietaryEnergyConsumed', 520, 'kcal'),
      dietary(2, 'DietaryCarbohydrates', 64, 'g'),
      dietary(3, 'DietaryProtein', 22, 'g'),
      dietary(4, 'DietaryFatTotal', 18, 'g'),
      dietary(5, 'DietaryProtein', 10, 'g', 90),
    ];
    const out = nutritionRecords([...input].reverse()).flatMap((r) => mapRecord('Nutrition', r));
    expect(out).toHaveLength(2);
    const meal = out.find((s) => s.external_id === uuid(1));
    expect(meal).toMatchObject({
      type: 'nutrition',
      values: { energy: 520, carbohydrate: 64, protein: 22, fat: 18 },
    });
    expect(out.find((s) => s.external_id === uuid(5))?.values).toEqual({ protein: 10 });
  });

  it('adds up foods logged at the same moment by the same app', () => {
    const out = nutritionRecords([
      dietary(1, 'DietaryEnergyConsumed', 300, 'kcal'),
      dietary(2, 'DietaryEnergyConsumed', 200, 'kcal'),
      dietary(3, 'DietaryProtein', 10, 'g'),
    ]).flatMap((r) => mapRecord('Nutrition', r));
    expect(out).toHaveLength(1);
    expect(out[0]).toMatchObject({ external_id: uuid(1), values: { energy: 500, protein: 10 } });
  });

  it('gives the same id and totals whatever order the samples arrive in', () => {
    const input = [
      dietary(1, 'DietaryEnergyConsumed', 300, 'kcal'),
      dietary(2, 'DietaryEnergyConsumed', 200, 'kcal'),
      dietary(3, 'DietaryProtein', 10, 'g'),
    ];
    const a = nutritionRecords(input).flatMap((r) => mapRecord('Nutrition', r));
    const b = nutritionRecords([...input].reverse()).flatMap((r) => mapRecord('Nutrition', r));
    expect(b).toEqual(a);
    expect(a[0]?.external_id).toBe(uuid(1));
  });

  it('does not join samples from different sources', () => {
    const out = nutritionRecords([
      dietary(1, 'DietaryProtein', 22, 'g'),
      quantity(2, 'DietaryFatTotal', 18, 'g', PHONE),
    ]);
    expect(out).toHaveLength(2);
  });
});

describe('the catalog', () => {
  it('asks for read access to component types, never a correlation', () => {
    expect(HK_PERMISSIONS).toContain('HKQuantityTypeIdentifierBloodPressureSystolic');
    expect(HK_PERMISSIONS).toContain('HKQuantityTypeIdentifierBloodPressureDiastolic');
    expect(HK_PERMISSIONS.filter((p) => p.startsWith('HKCorrelationTypeIdentifier'))).toEqual([]);
    expect(new Set(HK_PERMISSIONS).size).toBe(HK_PERMISSIONS.length);
  });

  it('takes labels and reasons from the Health Connect list, except two', () => {
    for (const t of HK_READ_TYPES) {
      const hc = HC_DATA_TYPES.find((d) => d.recordType === t.recordType);
      expect(t.label).toBe(hc?.label);
      if (t.recordType === 'HeartRateVariabilityRmssd') {
        expect(t.reason).toBe(
          'Heart rate variability (SDNN, as Apple measures it) trends, a recovery measure.',
        );
      } else if (t.recordType === 'Distance') {
        expect(t.reason).toBe('The distance of each workout.');
      } else {
        expect(t.reason).toBe(hc?.reason);
      }
      expect(t.sent).toBe(hc?.sent ?? true);
    }
  });

  it('lists the table in order with Distance unsent, and Nutrition units by identifier', () => {
    expect(HK_READ_TYPES.map((t) => t.recordType)).toEqual([
      'Steps',
      'Distance',
      'ActiveCaloriesBurned',
      'HeartRate',
      'RestingHeartRate',
      'HeartRateVariabilityRmssd',
      'SleepSession',
      'ExerciseSession',
      'Weight',
      'BodyFat',
      'LeanBodyMass',
      'BloodPressure',
      'BloodGlucose',
      'OxygenSaturation',
      'RespiratoryRate',
      'Vo2Max',
      'Nutrition',
    ]);
    const distance = HK_READ_TYPES.find((t) => t.recordType === 'Distance');
    expect(distance).toMatchObject({ sent: false, query: [] });
    expect(distance?.permissions).toHaveLength(3);
    const nutrition = HK_READ_TYPES.find((t) => t.recordType === 'Nutrition');
    expect(nutrition?.units).toEqual({
      HKQuantityTypeIdentifierDietaryEnergyConsumed: 'kcal',
      HKQuantityTypeIdentifierDietaryCarbohydrates: 'g',
      HKQuantityTypeIdentifierDietaryProtein: 'g',
      HKQuantityTypeIdentifierDietaryFatTotal: 'g',
    });
    expect(HK_READ_TYPES.find((t) => t.recordType === 'BloodPressure')?.kind).toBe('correlation');
  });

  it('asks for background delivery only of the types it sends', () => {
    expect(HK_BACKGROUND_TYPES).not.toContain('HKQuantityTypeIdentifierDistanceCycling');
    expect(HK_BACKGROUND_TYPES).toContain('HKQuantityTypeIdentifierStepCount');
  });
});
