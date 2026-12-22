import type { HcRecordType } from '@/health/catalog';
import {
  runSync,
  StoreLocked,
  type Cursor,
  type CursorStore,
  type IngestResult,
} from '@/health/engine';
import type { HkCategory, HkCorrelation, HkQuantity, HkWorkout } from '@/health/hk/convert';
import {
  decodeToken,
  encodeToken,
  makeHealthKitReader,
  PAGE_SIZE,
  type HealthKitApi,
  type WorkoutLike,
} from '@/health/hk/reader';
import type { Sample } from '@/health/mapping';

// Made-up data only. A small stand-in for HealthKit: each identifier keeps its samples in the order
// they were saved, an anchor is how many of them a query has passed, and a date filter matches the
// samples that overlap it (HealthKit's predicate without the strict options).

const DAY = 24 * 60 * 60 * 1000;
const HOUR = 60 * 60 * 1000;
const NOW = Date.UTC(2026, 11, 8, 12, 0);
const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const SOURCE = {
  sourceRevision: { source: { bundleIdentifier: 'com.example.app', name: 'Example' } },
  device: { manufacturer: 'Example Inc.', model: 'Watch' },
};

const STEPS = 'HKQuantityTypeIdentifierStepCount';
const SLEEP = 'HKCategoryTypeIdentifierSleepAnalysis';
const BP = 'HKCorrelationTypeIdentifierBloodPressure';
const WORKOUT = 'HKWorkoutTypeIdentifier';
const ENERGY = 'HKQuantityTypeIdentifierDietaryEnergyConsumed';
const CARBS = 'HKQuantityTypeIdentifierDietaryCarbohydrates';
const PROTEIN = 'HKQuantityTypeIdentifierDietaryProtein';
const FAT = 'HKQuantityTypeIdentifierDietaryFatTotal';

let next = 1;
beforeEach(() => {
  next = 1;
});

function quantity(type: string, startMs: number, value: number, endMs = startMs + 60_000) {
  return {
    ...SOURCE,
    uuid: uuid(next++),
    quantityType: type,
    quantity: value,
    unit: 'count',
    startDate: new Date(startMs),
    endDate: new Date(endMs),
    metadata: {},
  } satisfies HkQuantity;
}

function stage(value: number, startMs: number, endMs: number): HkCategory {
  return {
    ...SOURCE,
    uuid: uuid(next++),
    categoryType: SLEEP,
    value,
    startDate: new Date(startMs),
    endDate: new Date(endMs),
    metadata: {},
  };
}

type Dated = { startDate: Date | string; endDate: Date | string };
type Filter = { date?: { startDate?: Date; endDate?: Date } };
type Options = { filter?: object; limit: number; anchor?: string; ascending?: boolean };

const ms = (d: Date | string) => new Date(d).getTime();

function matches(s: Dated, filter?: object): boolean {
  const date = (filter as Filter | undefined)?.date;
  if (!date) return true;
  if (date.startDate && ms(s.endDate) < date.startDate.getTime()) return false;
  if (date.endDate && ms(s.startDate) >= date.endDate.getTime()) return false;
  return true;
}

function fakeHealthKit(
  data: Record<string, Dated[]> = {},
  opts: { emptyAnchor?: 'latest' | 'initial' } = {},
) {
  const saved = (id: string) => (data[id] ??= []);
  const window = <T extends Dated>(id: string, o: Options): T[] => {
    const found = saved(id).filter((s) => matches(s, o.filter)) as T[];
    found.sort((a, b) => (o.ascending ? 1 : -1) * (ms(a.startDate) - ms(b.startDate)));
    return o.limit > 0 ? found.slice(0, o.limit) : found;
  };
  const anchored = <T extends Dated>(id: string, o: Options) => {
    const all = saved(id);
    const from = o.anchor ? Number(o.anchor.slice(1)) : 0;
    const samples: T[] = [];
    let at = from;
    for (; at < all.length; at++) {
      if (o.limit > 0 && samples.length === o.limit) break;
      const s = all[at] as Dated;
      if (matches(s, o.filter)) samples.push(s as T);
    }
    // The worst case the reader must survive: an empty first query gives the initial anchor.
    const initial = !o.anchor && samples.length === 0 && opts.emptyAnchor === 'initial';
    return { samples, deletedSamples: [] as { uuid: string }[], newAnchor: `a${initial ? 0 : at}` };
  };
  const proxy = (w: HkWorkout): WorkoutLike & { dispose: jest.Mock; toJSON: jest.Mock } => ({
    toJSON: jest.fn(() => w),
    dispose: jest.fn(),
  });
  const proxies: ReturnType<typeof proxy>[] = [];
  const asProxies = (list: HkWorkout[]) => {
    const made = list.map(proxy);
    proxies.push(...made);
    return made;
  };

  const api = {
    queryQuantitySamples: jest.fn(async (id: string, o: Options & { unit?: string }) =>
      window<HkQuantity>(id, o),
    ),
    queryQuantitySamplesWithAnchor: jest.fn(async (id: string, o: Options & { unit?: string }) =>
      anchored<HkQuantity>(id, o),
    ),
    queryCategorySamples: jest.fn(async (id: string, o: Options) => window<HkCategory>(id, o)),
    queryCategorySamplesWithAnchor: jest.fn(async (id: string, o: Options) =>
      anchored<HkCategory>(id, o),
    ),
    queryCorrelationSamples: jest.fn(async (id: string, o: Options) =>
      window<HkCorrelation>(id, o),
    ),
    queryCorrelationSamplesWithAnchor: jest.fn(async (id: string, o: Options) => {
      const { samples, ...rest } = anchored<HkCorrelation>(id, o);
      return { correlations: samples, ...rest };
    }),
    queryWorkoutSamples: jest.fn(async (o: Options) => asProxies(window<HkWorkout>(WORKOUT, o))),
    queryWorkoutSamplesWithAnchor: jest.fn(async (o: Options) => {
      const { samples, ...rest } = anchored<HkWorkout>(WORKOUT, o);
      return { workouts: asProxies(samples), ...rest };
    }),
  } satisfies HealthKitApi;
  return { api, data, saved, proxies };
}

/** The options of a mocked call. */
const optionsOf = (fn: jest.Mock, call = 0, arg = 1) => fn.mock.calls[call][arg] as Options;
const dateOf = (o: Options) => (o.filter as Filter).date ?? {};

describe('decodeToken', () => {
  it('reads back what encodeToken wrote', () => {
    const token = { anchors: { [STEPS]: 'a5', other: null }, floor: NOW - DAY };
    expect(decodeToken(encodeToken(token))).toEqual(token);
  });

  it('is null for a missing or damaged token', () => {
    expect(decodeToken(undefined)).toBeNull();
    expect(decodeToken('not json')).toBeNull();
    expect(decodeToken('{"anchors":{}}')).toBeNull();
    expect(decodeToken('{"anchors":{"x":5},"floor":1}')).toBeNull();
    expect(decodeToken('{"anchors":[],"floor":1}')).toBeNull();
  });
});

describe('readRecords', () => {
  it('pages newest first and stops on a short page', async () => {
    const steps = Array.from({ length: PAGE_SIZE + 3 }, (_, i) =>
      quantity(STEPS, NOW - (i + 1) * 60 * 60_000, 10),
    );
    const hk = fakeHealthKit({ [STEPS]: steps });
    const reader = makeHealthKitReader(hk.api);

    const first = await reader.readRecords('Steps', NOW - 90 * DAY, NOW);
    expect(first.records).toHaveLength(PAGE_SIZE);
    expect(first.pageToken).toBeDefined();
    const o1 = optionsOf(hk.api.queryQuantitySamples);
    expect(o1).toMatchObject({ limit: PAGE_SIZE, ascending: false, unit: 'count' });
    expect(dateOf(o1)).toEqual({ startDate: new Date(NOW - 90 * DAY), endDate: new Date(NOW) });

    const oldest = ms((steps[PAGE_SIZE - 1] as HkQuantity).startDate);
    const second = await reader.readRecords('Steps', NOW - 90 * DAY, NOW, first.pageToken);
    // The next page ends just past the oldest start, so a sample sharing it is read again.
    expect(dateOf(optionsOf(hk.api.queryQuantitySamples, 1)).endDate).toEqual(new Date(oldest + 1));
    expect(second.pageToken).toBeUndefined();
    const ids = new Set([...first.records, ...second.records].map((r) => r.metadata?.id));
    expect(ids.size).toBe(PAGE_SIZE + 3);
  });

  it('loses no sample that shares its start with the end of a page', async () => {
    const at = NOW - DAY;
    const steps = [
      ...Array.from({ length: PAGE_SIZE - 1 }, (_, i) => quantity(STEPS, NOW - i * 60_000, 1)),
      quantity(STEPS, at, 2),
      quantity(STEPS, at, 3),
    ];
    const hk = fakeHealthKit({ [STEPS]: steps });
    const reader = makeHealthKitReader(hk.api);
    const first = await reader.readRecords('Steps', NOW - 90 * DAY, NOW + DAY);
    const second = await reader.readRecords('Steps', NOW - 90 * DAY, NOW + DAY, first.pageToken);
    const ids = new Set([...first.records, ...second.records].map((r) => r.metadata?.id));
    expect(ids.size).toBe(PAGE_SIZE + 1);
  });

  it('stops paging once a full page reaches the start of the window', async () => {
    const start = NOW - DAY;
    // A full page whose oldest sample began before the window and runs into it.
    const steps = Array.from({ length: PAGE_SIZE }, (_, i) =>
      quantity(STEPS, start - HOUR + i * 60_000, 1, start + HOUR),
    );
    const hk = fakeHealthKit({ [STEPS]: steps });
    const res = await makeHealthKitReader(hk.api).readRecords('Steps', start, NOW);
    expect(res.records).toHaveLength(PAGE_SIZE);
    expect(res.pageToken).toBeUndefined();
  });

  it('reads sleep and nutrition windows whole', async () => {
    const night = NOW - DAY;
    const hk = fakeHealthKit({
      [SLEEP]: [stage(4, night, night + HOUR), stage(3, night + HOUR, night + 2 * HOUR)],
      [ENERGY]: [quantity(ENERGY, night + 10 * HOUR, 500)],
      [PROTEIN]: [quantity(PROTEIN, night + 10 * HOUR, 30)],
    });
    const reader = makeHealthKitReader(hk.api);

    const sleep = await reader.readRecords('SleepSession', NOW - 90 * DAY, NOW);
    expect(optionsOf(hk.api.queryCategorySamples)).toMatchObject({ limit: 0, ascending: false });
    expect(sleep.pageToken).toBeUndefined();
    expect(sleep.records).toHaveLength(1);

    const food = await reader.readRecords('Nutrition', NOW - 90 * DAY, NOW);
    const queried = hk.api.queryQuantitySamples.mock.calls.map(([id, o]) => [id, o.limit, o.unit]);
    expect(queried).toEqual(
      expect.arrayContaining([
        [ENERGY, 0, 'kcal'],
        [CARBS, 0, 'g'],
        [PROTEIN, 0, 'g'],
        [FAT, 0, 'g'],
      ]),
    );
    expect(queried).toHaveLength(4);
    expect(food.pageToken).toBeUndefined();
    expect(food.records).toEqual([
      expect.objectContaining({ energy: { inKilocalories: 500 }, protein: { inGrams: 30 } }),
    ]);
  });

  it('reads blood pressure and workouts whole, disposing each workout once read', async () => {
    const at = NOW - DAY;
    const reading: HkCorrelation = {
      ...SOURCE,
      uuid: uuid(90),
      startDate: new Date(at),
      endDate: new Date(at),
      objects: [
        { ...quantity('HKQuantityTypeIdentifierBloodPressureSystolic', at, 120), unit: 'mmHg' },
        { ...quantity('HKQuantityTypeIdentifierBloodPressureDiastolic', at, 80), unit: 'mmHg' },
      ],
    };
    const run: HkWorkout = {
      ...SOURCE,
      uuid: uuid(91),
      startDate: new Date(at),
      endDate: new Date(at + HOUR),
      workoutActivityType: 37,
      totalDistance: { unit: 'meters', quantity: 5000 },
    };
    const hk = fakeHealthKit({ [BP]: [reading], [WORKOUT]: [run] });
    const reader = makeHealthKitReader(hk.api);

    const bp = await reader.readRecords('BloodPressure', NOW - 90 * DAY, NOW);
    expect(optionsOf(hk.api.queryCorrelationSamples)).toMatchObject({ limit: 0 });
    expect(bp.records).toEqual([
      expect.objectContaining({ systolic: { inMillimetersOfMercury: 120 } }),
    ]);

    const workouts = await reader.readRecords('ExerciseSession', NOW - 90 * DAY, NOW);
    expect(optionsOf(hk.api.queryWorkoutSamples, 0, 0)).toMatchObject({ limit: 0 });
    expect(workouts.records).toEqual([
      expect.objectContaining({ activity: 'running', totals: expect.anything() }),
    ]);
    const [proxy] = hk.proxies;
    expect(proxy?.dispose).toHaveBeenCalledTimes(1);
    expect(proxy?.toJSON.mock.invocationCallOrder[0]).toBeLessThan(
      proxy?.dispose.mock.invocationCallOrder[0] as number,
    );
  });

  it('returns nothing for distance and total calories', async () => {
    const hk = fakeHealthKit();
    const reader = makeHealthKitReader(hk.api);
    expect(await reader.readRecords('Distance', 0, NOW)).toEqual({ records: [] });
    expect(await reader.readRecords('TotalCaloriesBurned', 0, NOW)).toEqual({ records: [] });
    expect(await reader.workoutTotals('2026-12-07T10:00:00Z', '2026-12-07T11:00:00Z')).toEqual({});
  });
});

describe('getChanges', () => {
  it('starts a token from now without reading history', async () => {
    const hk = fakeHealthKit({
      [ENERGY]: [quantity(ENERGY, NOW - DAY, 500)],
      [CARBS]: [],
    });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const res = await reader.getChanges('Nutrition');
    expect(res).toMatchObject({ upserted: [], deleted: 0, expired: false, hasMore: false });
    const calls = hk.api.queryQuantitySamplesWithAnchor.mock.calls;
    expect(calls).toHaveLength(4);
    for (const [, o] of calls) {
      expect(o.limit).toBe(1);
      expect(o.anchor).toBeUndefined();
      expect(dateOf(o).startDate).toEqual(new Date(NOW));
    }
    expect(decodeToken(res.nextToken)).toEqual({
      anchors: { [ENERGY]: 'a1', [CARBS]: 'a0', [PROTEIN]: 'a0', [FAT]: 'a0' },
      floor: NOW - 90 * DAY,
    });
  });

  it("changes are filtered to the token's floor", async () => {
    const floor = NOW - 90 * DAY;
    const hk = fakeHealthKit({ [STEPS]: [] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    await reader.getChanges('Steps', encodeToken({ anchors: { [STEPS]: 'a7' }, floor }));
    const o = optionsOf(hk.api.queryQuantitySamplesWithAnchor);
    expect(o).toMatchObject({ anchor: 'a7', limit: PAGE_SIZE, unit: 'count' });
    expect(dateOf(o).startDate).toEqual(new Date(floor));
  });

  it('sends nothing older than the floor when an empty start gave the initial anchor', async () => {
    // Years of history, nothing from now on: the first query is empty and its anchor is HealthKit's
    // initial one, so the next query starts from the very beginning.
    const history = [400, 200, 95, 91, 60, 2].map((d) => quantity(STEPS, NOW - d * DAY, d));
    const hk = fakeHealthKit({ [STEPS]: history }, { emptyAnchor: 'initial' });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const fresh = await reader.getChanges('Steps');
    expect(decodeToken(fresh.nextToken)?.anchors[STEPS]).toBe('a0');

    const res = await reader.getChanges('Steps', fresh.nextToken);
    const values = res.upserted.map((r) => r.count);
    expect(values).toEqual([60, 2]);
    expect(decodeToken(res.nextToken)?.floor).toBe(NOW - 90 * DAY);
  });

  it('follows every identifier and reports more when one page is full', async () => {
    const meal = (i: number) => NOW - DAY + i * 60_000;
    const hk = fakeHealthKit({
      [ENERGY]: Array.from({ length: PAGE_SIZE + 5 }, (_, i) => quantity(ENERGY, meal(i), 100)),
      [PROTEIN]: [quantity(PROTEIN, meal(0), 10), quantity(PROTEIN, meal(1), 10)],
    });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const token = encodeToken({
      anchors: { [ENERGY]: 'a0', [CARBS]: 'a0', [PROTEIN]: 'a0', [FAT]: 'a0' },
      floor: NOW - 90 * DAY,
    });
    const res = await reader.getChanges('Nutrition', token);
    expect(res.hasMore).toBe(true);
    const anchors = decodeToken(res.nextToken)?.anchors;
    expect(anchors).toEqual({
      [ENERGY]: `a${PAGE_SIZE}`,
      [CARBS]: 'a0',
      [PROTEIN]: 'a2',
      [FAT]: 'a0',
    });
    expect(decodeToken(res.nextToken)?.floor).toBe(NOW - 90 * DAY);

    const after = await reader.getChanges('Nutrition', res.nextToken);
    expect(after.hasMore).toBe(false);
  });

  it('counts deleted samples', async () => {
    const hk = fakeHealthKit({ [STEPS]: [] });
    hk.api.queryQuantitySamplesWithAnchor.mockResolvedValueOnce({
      samples: [],
      deletedSamples: [{ uuid: uuid(1) }, { uuid: uuid(2) }],
      newAnchor: 'a9',
    });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const res = await reader.getChanges('Steps', encodeToken({ anchors: {}, floor: 0 }));
    expect(res.deleted).toBe(2);
  });

  it('treats a damaged token as expired', async () => {
    const hk = fakeHealthKit();
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    await expect(reader.getChanges('Steps', 'not json')).resolves.toMatchObject({
      expired: true,
      upserted: [],
    });
    expect(hk.api.queryQuantitySamplesWithAnchor).not.toHaveBeenCalled();
  });

  it('returns a whole night when one stage changes', async () => {
    const night = NOW - DAY;
    const stages = [
      stage(0, night - 15 * 60_000, night), // in bed
      stage(3, night, night + HOUR),
      stage(4, night + HOUR, night + 2 * HOUR),
      stage(5, night + 2 * HOUR, night + 3 * HOUR),
      stage(3, night + 3 * HOUR, night + 4 * HOUR),
    ];
    // Another night, far enough away that the re-read never reaches it.
    const earlier = [stage(3, night - 3 * DAY, night - 3 * DAY + HOUR)];
    const hk = fakeHealthKit({ [SLEEP]: [...earlier, ...stages] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const rem = stage(5, night + 4 * HOUR, night + 5 * HOUR);
    hk.saved(SLEEP).push(rem);

    const token = encodeToken({ anchors: { [SLEEP]: 'a6' }, floor: NOW - 90 * DAY });
    const res = await reader.getChanges('SleepSession', token);
    expect(res.upserted).toHaveLength(1);
    expect(res.upserted[0]?.stages).toHaveLength(5);
    const reread = optionsOf(hk.api.queryCategorySamples);
    expect(reread.limit).toBe(0);
    expect(dateOf(reread)).toEqual({
      startDate: new Date(night + 4 * HOUR - 12 * HOUR),
      endDate: new Date(night + 5 * HOUR + 12 * HOUR),
    });
  });

  it('returns a whole meal when one of its nutrients changes', async () => {
    const at = NOW - DAY;
    const energy = quantity(ENERGY, at, 600);
    const protein = quantity(PROTEIN, at, 35);
    const hk = fakeHealthKit({ [ENERGY]: [energy], [PROTEIN]: [] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    // Only the protein is new since the token; the energy was saved before it.
    hk.saved(PROTEIN).push(protein);
    const token = encodeToken({
      anchors: { [ENERGY]: 'a1', [CARBS]: 'a0', [PROTEIN]: 'a0', [FAT]: 'a0' },
      floor: NOW - 90 * DAY,
    });
    const res = await reader.getChanges('Nutrition', token);
    expect(res.upserted).toEqual([
      expect.objectContaining({
        metadata: expect.objectContaining({ id: energy.uuid }),
        energy: { inKilocalories: 600 },
        protein: { inGrams: 35 },
      }),
    ]);
  });

  it('returns a meal whose nutrients have no duration', async () => {
    // Food apps often save a meal at one instant, start equal to end.
    const at = NOW - DAY;
    const energy = quantity(ENERGY, at, 450, at);
    const protein = quantity(PROTEIN, at, 20, at);
    const hk = fakeHealthKit({ [ENERGY]: [energy], [PROTEIN]: [protein] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const token = encodeToken({
      anchors: { [ENERGY]: 'a0', [CARBS]: 'a0', [PROTEIN]: 'a0', [FAT]: 'a0' },
      floor: NOW - 90 * DAY,
    });
    const res = await reader.getChanges('Nutrition', token);
    expect(res.upserted).toEqual([
      expect.objectContaining({ energy: { inKilocalories: 450 }, protein: { inGrams: 20 } }),
    ]);
  });

  it('returns a night when the changed sample has no duration', async () => {
    const night = NOW - DAY;
    const hk = fakeHealthKit({
      [SLEEP]: [stage(3, night, night + HOUR), stage(4, night + HOUR, night + HOUR)],
    });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const token = encodeToken({ anchors: { [SLEEP]: 'a1' }, floor: NOW - 90 * DAY });
    const res = await reader.getChanges('SleepSession', token);
    expect(res.upserted).toHaveLength(1);
    expect(res.upserted[0]?.stages).toHaveLength(2);
  });

  it('treats an anchor HealthKit cannot decode as expired', async () => {
    for (const message of [
      '[react-native-healthkit] Error recreating HKQueryAnchor object: archive held a different type',
      '[react-native-healthkit] Invalid base64 string: %%%',
    ]) {
      const hk = fakeHealthKit({ [STEPS]: [] });
      hk.api.queryQuantitySamplesWithAnchor.mockRejectedValueOnce(new Error(message));
      const reader = makeHealthKitReader(hk.api, { now: () => NOW });
      const token = encodeToken({ anchors: { [STEPS]: 'damaged' }, floor: NOW - 90 * DAY });
      await expect(reader.getChanges('Steps', token)).resolves.toMatchObject({
        expired: true,
        upserted: [],
      });
    }
  });

  it('lets a locked store stop the run rather than call the token expired', async () => {
    const hk = fakeHealthKit({ [STEPS]: [] });
    hk.api.queryQuantitySamplesWithAnchor.mockRejectedValueOnce(new Error(LOCKED));
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const token = encodeToken({ anchors: { [STEPS]: 'a3' }, floor: NOW - 90 * DAY });
    await expect(reader.getChanges('Steps', token)).rejects.toBeInstanceOf(StoreLocked);
  });

  it('tells a locked store apart from other HealthKit errors', async () => {
    const hk = fakeHealthKit({ [STEPS]: [quantity(STEPS, NOW - DAY, 5)] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    // How the library passes HealthKit's errorDatabaseInaccessible (code 6) to JavaScript.
    for (const message of [LOCKED, 'Protected health data is inaccessible']) {
      hk.api.queryQuantitySamples.mockRejectedValueOnce(new Error(message));
      await expect(reader.readRecords('Steps', NOW - 2 * DAY, NOW)).rejects.toBeInstanceOf(
        StoreLocked,
      );
    }
    hk.api.queryQuantitySamplesWithAnchor.mockRejectedValueOnce(new Error(LOCKED));
    await expect(reader.getChanges('Steps')).rejects.toBeInstanceOf(StoreLocked);

    const other =
      'Error Domain=com.apple.healthkit Code=5 "Authorization not determined" UserInfo={NSLocalizedDescription=Authorization not determined}';
    hk.api.queryQuantitySamples.mockRejectedValueOnce(new Error(other));
    const err = await reader.readRecords('Steps', NOW - 2 * DAY, NOW).catch((e: unknown) => e);
    expect(err).not.toBeInstanceOf(StoreLocked);
    expect((err as Error).message).toBe(other);
  });

  it('reads correlations and workouts from their own fields', async () => {
    const at = NOW - DAY;
    const hk = fakeHealthKit({
      [BP]: [
        {
          ...SOURCE,
          uuid: uuid(80),
          startDate: new Date(at),
          endDate: new Date(at),
          objects: [
            { ...quantity('HKQuantityTypeIdentifierBloodPressureSystolic', at, 118), unit: 'mmHg' },
            { ...quantity('HKQuantityTypeIdentifierBloodPressureDiastolic', at, 76), unit: 'mmHg' },
          ],
        } as HkCorrelation,
      ],
      [WORKOUT]: [
        {
          ...SOURCE,
          uuid: uuid(81),
          startDate: new Date(at),
          endDate: new Date(at + HOUR),
          workoutActivityType: 52,
        } as HkWorkout,
      ],
    });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const token = (id: string) => encodeToken({ anchors: { [id]: 'a0' }, floor: 0 });

    const bp = await reader.getChanges('BloodPressure', token(BP));
    expect(bp.upserted).toEqual([
      expect.objectContaining({ diastolic: { inMillimetersOfMercury: 76 } }),
    ]);
    expect(decodeToken(bp.nextToken)?.anchors[BP]).toBe('a1');

    const workouts = await reader.getChanges('ExerciseSession', token(WORKOUT));
    expect(workouts.upserted).toEqual([expect.objectContaining({ activity: 'walking' })]);
    expect(decodeToken(workouts.nextToken)?.anchors[WORKOUT]).toBe('a1');
  });

  it('disposes workouts once read', async () => {
    const at = NOW - DAY;
    const workout = (n: number): HkWorkout => ({
      ...SOURCE,
      uuid: uuid(n),
      startDate: new Date(at + n * HOUR),
      endDate: new Date(at + n * HOUR + 1_800_000),
      workoutActivityType: 37,
    });
    const hk = fakeHealthKit({ [WORKOUT]: [workout(1), workout(2)] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    await reader.getChanges('ExerciseSession', encodeToken({ anchors: {}, floor: 0 }));
    expect(hk.proxies).toHaveLength(2);
    for (const p of hk.proxies) {
      expect(p.dispose).toHaveBeenCalledTimes(1);
      expect(p.toJSON.mock.invocationCallOrder[0]).toBeLessThan(
        p.dispose.mock.invocationCallOrder[0] as number,
      );
    }
  });

  it('gives distance an empty change list with a token that still decodes', async () => {
    const hk = fakeHealthKit();
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const fresh = await reader.getChanges('Distance');
    expect(decodeToken(fresh.nextToken)).toEqual({ anchors: {}, floor: NOW - 90 * DAY });
    const res = await reader.getChanges('Distance', fresh.nextToken);
    expect(res).toMatchObject({ upserted: [], deleted: 0, expired: false, hasMore: false });
  });

  it('takes the floor from floorDays', async () => {
    const reader = makeHealthKitReader(fakeHealthKit().api, { now: () => NOW, floorDays: 30 });
    const res = await reader.getChanges('Steps');
    expect(decodeToken(res.nextToken)?.floor).toBe(NOW - 30 * DAY);
  });
});

class MemoryCursors implements CursorStore {
  map = new Map<HcRecordType, Cursor>();
  async get(type: HcRecordType) {
    return this.map.get(type) ?? null;
  }
  async set(type: HcRecordType, cursor: Cursor) {
    this.map.set(type, cursor);
  }
}

function fakePost() {
  const calls: Sample[][] = [];
  const post = jest.fn(async (samples: Sample[]): Promise<IngestResult> => {
    calls.push(samples);
    return {
      platform: 'apple_health',
      received: samples.length,
      stored: samples.length,
      duplicates: 0,
      rejected: [],
      stored_by_type: {},
      glucose_readings_added: 0,
      blood_pressure_added: 0,
    };
  });
  return { post, calls };
}

const LOCKED =
  'Error Domain=com.apple.healthkit Code=6 "Protected health data is inaccessible" UserInfo={NSLocalizedDescription=Protected health data is inaccessible}';

describe('through the engine', () => {
  it('stops for the whole run when the phone locks, and the next run carries on', async () => {
    // Two pages of steps: the phone locks after the first one is sent.
    const history = Array.from({ length: PAGE_SIZE + 5 }, (_, i) =>
      quantity(STEPS, NOW - DAY - i * 60_000, i),
    );
    const hk = fakeHealthKit({ [STEPS]: history, [SLEEP]: [] });
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const cursors = new MemoryCursors();
    const granted = new Set<HcRecordType>(['Steps', 'SleepSession']);
    let locked = false;
    const query = hk.api.queryQuantitySamples.getMockImplementation()!;
    hk.api.queryQuantitySamples.mockImplementation(async (id, o) => {
      if (locked) throw new Error(LOCKED);
      return query(id, o);
    });
    hk.api.queryCategorySamples.mockImplementation(async () => {
      throw new Error(LOCKED);
    });

    const first = fakePost();
    const send = first.post.getMockImplementation()!;
    first.post.mockImplementation(async (samples: Sample[]) => {
      locked = true;
      return send(samples);
    });
    const r1 = await runSync({
      reader,
      post: first.post,
      cursors,
      granted,
      backfillDays: 90,
      now: () => NOW,
    });
    expect(r1).toMatchObject({ ok: true, more: true });
    expect(r1.error).toBeUndefined();
    expect(r1.byType.Steps?.error).toBeUndefined();
    expect(r1.byType.SleepSession).toBeUndefined(); // never reached
    expect(first.calls.flat()).toHaveLength(PAGE_SIZE);
    // The place is the oldest sample sent, not past the page that could not be read.
    const oldestSent = NOW - DAY - (PAGE_SIZE - 1) * 60_000;
    expect(cursors.map.get('Steps')?.pending?.before).toBe(oldestSent + 1);

    locked = false;
    hk.api.queryCategorySamples.mockImplementation(async () => []);
    const second = fakePost();
    const r2 = await runSync({
      reader,
      post: second.post,
      cursors,
      granted,
      backfillDays: 90,
      now: () => NOW,
    });
    expect(r2.ok).toBe(true);
    expect(r2.more).toBeFalsy();
    // The rest, from the place on (the oldest sent comes again, a duplicate the server ignores).
    const rest = new Set(second.calls.flat().map((s) => s.value));
    expect([...rest].sort((a, b) => Number(a) - Number(b))).toEqual([
      999, 1000, 1001, 1002, 1003, 1004,
    ]);
    const all = new Set([...first.calls.flat(), ...second.calls.flat()].map((s) => s.external_id));
    expect(all.size).toBe(history.length);
    expect(cursors.map.get('Steps')?.pending).toBeUndefined();
  });

  it('still reports any other reading error per type', async () => {
    const hk = fakeHealthKit({ [STEPS]: [quantity(STEPS, NOW - DAY, 5)], [SLEEP]: [] });
    hk.api.queryCategorySamples.mockRejectedValue(new Error('Authorization not determined'));
    const reader = makeHealthKitReader(hk.api, { now: () => NOW });
    const { post } = fakePost();
    const report = await runSync({
      reader,
      post,
      cursors: new MemoryCursors(),
      granted: new Set<HcRecordType>(['Steps', 'SleepSession']),
      sourceName: 'Apple Health',
      now: () => NOW,
    });
    expect(report.ok).toBe(false);
    expect(report.more).toBeFalsy();
    expect(report.byType.SleepSession?.error).toBe('Authorization not determined');
    expect(report.byType.Steps?.sent).toBe(1);
    expect(report.error).toMatch(/^Some data could not be read from Apple Health \(1 type\)/);
  });
  it('runs a first sync and then changes through the engine', async () => {
    const history = [1, 30, 89, 120].map((d) => quantity(STEPS, NOW - d * DAY, d));
    const hk = fakeHealthKit({ [STEPS]: history });
    let now = NOW;
    const reader = makeHealthKitReader(hk.api, { now: () => now });
    const cursors = new MemoryCursors();
    const granted = new Set<HcRecordType>(['Steps']);

    const first = fakePost();
    const r1 = await runSync({
      reader,
      post: first.post,
      cursors,
      granted,
      backfillDays: 90,
      now: () => now,
    });
    expect(r1.ok).toBe(true);
    expect(first.calls.flat().map((s) => s.value)).toEqual([1, 30, 89]);

    now = NOW + HOUR;
    const added = quantity(STEPS, NOW + 30 * 60_000, 42);
    hk.saved(STEPS).push(added);
    const second = fakePost();
    const r2 = await runSync({
      reader,
      post: second.post,
      cursors,
      granted,
      backfillDays: 90,
      now: () => now,
    });
    expect(r2.ok).toBe(true);
    expect(second.calls.flat()).toEqual([expect.objectContaining({ external_id: added.uuid })]);
    const saved = cursors.map.get('Steps');
    expect(decodeToken(saved?.token ?? undefined)?.anchors[STEPS]).toBe('a5');
  });
});
