import { mapRecord, exerciseName, mapHeartRate } from '@/health/mapping';
import type { HcRecordType } from '@/health/catalog';
import { withOffset, zoneOffsetAt } from '@/health/time';

// Made-up records in the shapes react-native-health-connect returns.
const EST = { id: '-05:00', totalSeconds: -5 * 3600 };
const meta = (id: string) => ({
  id,
  dataOrigin: 'com.example.tracker',
  device: { manufacturer: 'Example', model: 'Watch 1' },
});
const origin = { source_app: 'com.example.tracker', device: 'Example Watch 1' };

describe('withOffset', () => {
  it('writes the local time with the record offset', () => {
    expect(withOffset('2026-12-05T12:30:00Z', EST)).toBe('2026-12-05T07:30:00-05:00');
    expect(withOffset('2026-12-05T12:30:00Z', { id: '+05:30', totalSeconds: 19800 })).toBe(
      '2026-12-05T18:00:00+05:30',
    );
    expect(withOffset('2026-12-05T12:30:00.250Z', { totalSeconds: 0 })).toBe(
      '2026-12-05T12:30:00.250+00:00',
    );
  });

  it('falls back to the device offset when the record has none', () => {
    const out = withOffset('2026-12-05T12:30:00Z');
    expect(out).toMatch(/^2026-12-0\dT\d\d:\d\d:00[+-]\d\d:\d\d$/);
    expect(Date.parse(out)).toBe(Date.parse('2026-12-05T12:30:00Z'));
  });
});

const cases: [HcRecordType, Record<string, unknown>, Record<string, unknown>][] = [
  [
    'Steps',
    {
      startTime: '2026-12-05T14:00:00Z',
      endTime: '2026-12-05T14:10:00Z',
      startZoneOffset: EST,
      endZoneOffset: EST,
      count: 812,
      metadata: meta('s1'),
    },
    {
      type: 'steps',
      external_id: 's1',
      start: '2026-12-05T09:00:00-05:00',
      end: '2026-12-05T09:10:00-05:00',
      value: 812,
      unit: 'count',
    },
  ],
  [
    'ActiveCaloriesBurned',
    {
      startTime: '2026-12-05T14:00:00Z',
      endTime: '2026-12-05T15:00:00Z',
      startZoneOffset: EST,
      energy: { inKilocalories: 120.5, inCalories: 120500 },
      metadata: meta('a1'),
    },
    {
      type: 'active_energy',
      start: '2026-12-05T09:00:00-05:00',
      end: '2026-12-05T10:00:00-05:00',
      value: 120.5,
      unit: 'kcal',
    },
  ],
  [
    'RestingHeartRate',
    { time: '2026-12-05T11:00:00Z', zoneOffset: EST, beatsPerMinute: 54, metadata: meta('r1') },
    { type: 'resting_heart_rate', start: '2026-12-05T06:00:00-05:00', value: 54, unit: 'bpm' },
  ],
  [
    'HeartRateVariabilityRmssd',
    {
      time: '2026-12-05T08:00:00Z',
      zoneOffset: EST,
      heartRateVariabilityMillis: 41.2,
      metadata: meta('v1'),
    },
    { type: 'hrv_rmssd', value: 41.2, unit: 'ms' },
  ],
  [
    'Weight',
    {
      time: '2026-12-05T12:00:00Z',
      zoneOffset: EST,
      weight: { inKilograms: 80.25, inPounds: 176.9 },
      metadata: meta('w1'),
    },
    { type: 'weight', value: 80.25, unit: 'kg' },
  ],
  [
    'BodyFat',
    { time: '2026-12-05T12:00:00Z', zoneOffset: EST, percentage: 22.4, metadata: meta('f1') },
    { type: 'body_fat', value: 22.4, unit: '%' },
  ],
  [
    'LeanBodyMass',
    {
      time: '2026-12-05T12:00:00Z',
      zoneOffset: EST,
      mass: { inKilograms: 60.1 },
      metadata: meta('l1'),
    },
    { type: 'lean_mass', value: 60.1, unit: 'kg' },
  ],
  [
    'BloodPressure',
    {
      time: '2026-12-05T12:45:00Z',
      zoneOffset: EST,
      systolic: { inMillimetersOfMercury: 118 },
      diastolic: { inMillimetersOfMercury: 76 },
      metadata: meta('b1'),
    },
    {
      type: 'blood_pressure',
      start: '2026-12-05T07:45:00-05:00',
      values: { systolic: 118, diastolic: 76 },
      unit: 'mmHg',
    },
  ],
  [
    'BloodGlucose',
    {
      time: '2026-12-05T12:30:00Z',
      zoneOffset: EST,
      level: { inMilligramsPerDeciliter: 101, inMillimolesPerLiter: 5.6 },
      metadata: meta('g1'),
    },
    { type: 'glucose', start: '2026-12-05T07:30:00-05:00', value: 101, unit: 'mg/dL' },
  ],
  [
    'OxygenSaturation',
    { time: '2026-12-05T07:00:00Z', zoneOffset: EST, percentage: 96, metadata: meta('o1') },
    { type: 'spo2', value: 96, unit: '%' },
  ],
  [
    'RespiratoryRate',
    { time: '2026-12-05T07:00:00Z', zoneOffset: EST, rate: 14.5, metadata: meta('rr1') },
    { type: 'respiratory_rate', value: 14.5, unit: '/min' },
  ],
  [
    'Vo2Max',
    {
      time: '2026-12-05T07:00:00Z',
      zoneOffset: EST,
      vo2MillilitersPerMinuteKilogram: 44,
      metadata: meta('x1'),
    },
    { type: 'vo2max', value: 44, unit: 'mL/kg/min' },
  ],
  [
    'Nutrition',
    {
      startTime: '2026-12-05T17:00:00Z',
      endTime: '2026-12-05T17:20:00Z',
      startZoneOffset: EST,
      energy: { inKilocalories: 520 },
      totalCarbohydrate: { inGrams: 60 },
      protein: { inGrams: 30 },
      totalFat: { inGrams: 18 },
      name: 'Made-up lunch',
      metadata: meta('n1'),
    },
    {
      type: 'nutrition',
      start: '2026-12-05T12:00:00-05:00',
      values: { energy: 520, carbohydrate: 60, protein: 30, fat: 18 },
      units: { energy: 'kcal', carbohydrate: 'g', protein: 'g', fat: 'g' },
    },
  ],
];

describe('zoneOffsetAt', () => {
  it('gives the offset of a named zone, with summer time', () => {
    expect(zoneOffsetAt('America/New_York', Date.UTC(2026, 11, 5, 12))).toEqual({
      totalSeconds: -18000,
    });
    expect(zoneOffsetAt('America/New_York', Date.UTC(2026, 6, 5, 12))).toEqual({
      totalSeconds: -14400,
    });
  });

  it('is undefined for a missing or unknown zone', () => {
    expect(zoneOffsetAt('Not/AZone', 0)).toBeUndefined();
    expect(zoneOffsetAt(undefined, 0)).toBeUndefined();
  });
});

describe('mapRecord', () => {
  it('sends SDNN as hrv_sdnn and RMSSD as hrv_rmssd', () => {
    const base = {
      time: '2026-12-05T08:00:00Z',
      zoneOffset: EST,
      metadata: meta('x'),
      heartRateVariabilityMillis: 48.2,
    };
    expect(mapRecord('HeartRateVariabilityRmssd', { ...base, measure: 'sdnn' })[0]).toMatchObject({
      type: 'hrv_sdnn',
      value: 48.2,
      unit: 'ms',
    });
    expect(mapRecord('HeartRateVariabilityRmssd', base)[0]?.type).toBe('hrv_rmssd');
  });

  it("uses a workout's own totals and activity", () => {
    const [s] = mapRecord('ExerciseSession', {
      startTime: '2026-12-05T12:00:00Z',
      endTime: '2026-12-05T13:00:00Z',
      startZoneOffset: EST,
      endZoneOffset: EST,
      metadata: meta('w9'),
      exerciseType: 0,
      activity: 'running',
      totals: { energyKcal: 410, distanceMeters: 6200 },
    });
    expect(s).toMatchObject({ activity: 'running', values: { energy: 410, distance: 6.2 } });
  });

  it.each(cases)('maps %s', (type, record, expected) => {
    const [sample, ...rest] = mapRecord(type, record);
    expect(rest).toHaveLength(0);
    expect(sample).toMatchObject({ ...origin, ...expected });
  });

  it('maps a sleep session with its stages, leaving unknown stages out', () => {
    const [s] = mapRecord('SleepSession', {
      startTime: '2026-12-05T04:10:00Z',
      endTime: '2026-12-05T11:40:00Z',
      startZoneOffset: EST,
      endZoneOffset: EST,
      metadata: meta('sl1'),
      stages: [
        { startTime: '2026-12-05T06:00:00Z', endTime: '2026-12-05T07:15:00Z', stage: 5 },
        { startTime: '2026-12-05T04:10:00Z', endTime: '2026-12-05T06:00:00Z', stage: 4 },
        { startTime: '2026-12-05T07:15:00Z', endTime: '2026-12-05T07:20:00Z', stage: 0 },
        { startTime: '2026-12-05T07:20:00Z', endTime: '2026-12-05T08:00:00Z', stage: 6 },
        { startTime: '2026-12-05T08:00:00Z', endTime: '2026-12-05T08:05:00Z', stage: 1 },
      ],
    });
    expect(s).toMatchObject({
      type: 'sleep',
      external_id: 'sl1',
      start: '2026-12-04T23:10:00-05:00',
      end: '2026-12-05T06:40:00-05:00',
    });
    expect(s?.stages?.map((x) => x.stage)).toEqual(['light', 'deep', 'rem', 'awake']);
    expect(s?.stages?.[0]).toEqual({
      stage: 'light',
      start: '2026-12-04T23:10:00-05:00',
      end: '2026-12-05T01:00:00-05:00',
    });
  });

  it('sends a sleep session without stages as null stages', () => {
    const [s] = mapRecord('SleepSession', {
      startTime: '2026-12-05T04:00:00Z',
      endTime: '2026-12-05T11:00:00Z',
      metadata: meta('sl2'),
    });
    expect(s?.stages).toBeNull();
  });

  it('maps a workout with its activity, energy and distance', () => {
    const [w] = mapRecord(
      'ExerciseSession',
      {
        startTime: '2026-12-05T22:00:00Z',
        endTime: '2026-12-05T22:40:00Z',
        startZoneOffset: EST,
        exerciseType: 56,
        metadata: meta('e1'),
      },
      { energyKcal: 410, distanceMeters: 6200 },
    );
    expect(w).toMatchObject({
      type: 'workout',
      activity: 'running',
      start: '2026-12-05T17:00:00-05:00',
      end: '2026-12-05T17:40:00-05:00',
      values: { energy: 410, distance: 6.2 },
      units: { energy: 'kcal', distance: 'km' },
    });
    const [bare] = mapRecord('ExerciseSession', {
      startTime: '2026-12-05T22:00:00Z',
      endTime: '2026-12-05T22:40:00Z',
      exerciseType: 999,
      metadata: meta('e2'),
    });
    expect(bare).toMatchObject({ activity: 'other_workout', values: null, units: null });
    expect(exerciseName(79)).toBe('walking');
  });

  it('never sends distance or total calories on their own', () => {
    const r = {
      startTime: '2026-12-05T14:00:00Z',
      endTime: '2026-12-05T15:00:00Z',
      distance: { inMeters: 1000 },
      energy: { inKilocalories: 100 },
      metadata: meta('d1'),
    };
    expect(mapRecord('Distance', r)).toEqual([]);
    expect(mapRecord('TotalCaloriesBurned', r)).toEqual([]);
  });

  it('skips records without an id, a value or a readable time', () => {
    expect(mapRecord('Weight', { time: '2026-12-05T12:00:00Z', weight: {} })).toEqual([]);
    expect(
      mapRecord('Weight', { time: '2026-12-05T12:00:00Z', weight: {}, metadata: meta('w') }),
    ).toEqual([]);
    expect(
      mapRecord('Weight', { time: 'nope', weight: { inKilograms: 80 }, metadata: meta('w') }),
    ).toEqual([]);
    expect(
      mapRecord('Nutrition', {
        ...cases[12]![1],
        energy: undefined,
        protein: undefined,
        totalCarbohydrate: undefined,
        totalFat: undefined,
      }),
    ).toEqual([]);
  });

  it('uses mmol/L for glucose when that is all there is', () => {
    const [g] = mapRecord('BloodGlucose', {
      time: '2026-12-05T12:30:00Z',
      level: { inMillimolesPerLiter: 5.6 },
      metadata: meta('g2'),
    });
    expect(g).toMatchObject({ value: 5.6, unit: 'mmol/L' });
  });
});

describe('heart rate', () => {
  it('keeps one mean per 5 minute slot, with stable ids', () => {
    const samples = [];
    // One a second for 12 minutes from 03:00 UTC, 50 then 60 bpm.
    for (let s = 0; s < 12 * 60; s++) {
      samples.push({
        time: new Date(Date.UTC(2026, 11, 5, 3, 0, s)).toISOString(),
        beatsPerMinute: s < 300 ? 50 : 60,
      });
    }
    const record = {
      startTime: samples[0]!.time,
      endTime: samples[samples.length - 1]!.time,
      startZoneOffset: EST,
      samples,
      metadata: meta('hr1'),
    };
    const out = mapHeartRate(record);
    expect(out).toHaveLength(3);
    expect(out.map((s) => s.value)).toEqual([50, 60, 60]);
    expect(out[0]).toMatchObject({
      type: 'heart_rate',
      unit: 'bpm',
      start: '2026-12-04T22:02:30-05:00',
      external_id: `hr1:${Date.UTC(2026, 11, 5, 3, 0) / 1000}`,
    });
    // The same record read again gives the same ids, so the server sees duplicates.
    expect(mapHeartRate(record).map((s) => s.external_id)).toEqual(out.map((s) => s.external_id));
  });
});
