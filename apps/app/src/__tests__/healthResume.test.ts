import { ApiError } from '@/api/client';
import { memoryBackend } from '@/auth/tokenStore';
import type { HcRecordType } from '@/health/catalog';
import {
  runSync,
  type HealthConnectReader,
  type IngestResult,
  type SyncOptions,
} from '@/health/engine';
import type { Sample } from '@/health/mapping';
import type { AnyRecord } from '@/health/records';
import { HealthConnectStorage } from '@/health/storage';

// A made-up phone and server, to interrupt syncs at every point and see that nothing is missing.

const MIN = 60_000;
const DAY = 24 * 60 * MIN;
const START = Date.UTC(2026, 11, 8, 12, 0);

type Written = { type: HcRecordType; at: number; id: string };

/** Health Connect: pages newest first, a log of changes, tokens that expire after 30 days. */
class Phone {
  clock = START;
  records: Written[] = [];
  log: (Written & { loggedAt: number })[] = [];
  granted = new Set<HcRecordType>(['Steps', 'Weight']);
  reads: { type: HcRecordType; from: number; to: number }[] = [];
  tokensTaken = 0;
  beforeRead?: () => void;

  constructor(readonly pageSize = 4) {}

  write(type: HcRecordType, id: string, at: number) {
    const w = { type, id, at };
    this.records.push(w);
    this.log.push({ ...w, loggedAt: this.clock });
  }

  private toRecord(w: Written): AnyRecord {
    const metadata = { id: w.id, dataOrigin: 'com.example.tracker' };
    const time = new Date(w.at).toISOString();
    if (w.type === 'Weight') return { time, weight: { inKilograms: 70 }, metadata };
    if (w.type === 'HeartRate') {
      // Three 5 minute slots, so three samples for one record.
      const samples = [0, 5, 10].map((m) => ({
        time: new Date(w.at + m * MIN).toISOString(),
        beatsPerMinute: 60,
      }));
      return { startTime: time, endTime: time, samples, metadata };
    }
    return { startTime: time, endTime: new Date(w.at + MIN).toISOString(), count: 5, metadata };
  }

  private check(type: HcRecordType) {
    if (!this.granted.has(type)) throw new Error('SecurityException');
  }

  reader: HealthConnectReader = {
    readRecords: async (type, from, to, pageToken) => {
      this.check(type);
      this.reads.push({ type, from, to });
      const found = this.records
        .filter((r) => r.type === type && r.at >= from && r.at < to)
        .sort((a, b) => b.at - a.at || (a.id < b.id ? -1 : 1));
      const first = Number(pageToken ?? 0);
      const next = first + this.pageSize;
      const page = found.slice(first, next).map((r) => this.toRecord(r));
      this.beforeRead?.();
      return { records: page, pageToken: next < found.length ? String(next) : undefined };
    },
    getChanges: async (type, token) => {
      this.check(type);
      if (!token) {
        this.tokensTaken++;
        const nextToken = `${this.log.length}@${this.clock}`;
        return { upserted: [], deleted: 0, nextToken, expired: false, hasMore: false };
      }
      const [seen, taken] = token.split('@').map(Number) as [number, number];
      if (this.clock - taken > 30 * DAY) {
        return { upserted: [], deleted: 0, nextToken: '', expired: true, hasMore: false };
      }
      const page = this.log.slice(seen, seen + this.pageSize);
      const end = seen + page.length;
      return {
        upserted: page.filter((w) => w.type === type).map((w) => this.toRecord(w)),
        deleted: 0,
        nextToken: `${end}@${this.clock}`,
        expired: false,
        hasMore: end < this.log.length,
      };
    },
    workoutTotals: async () => ({}),
  };
}

class Server {
  ids = new Set<string>();
  received: string[] = [];
  batches = 0;
  /** Refuse from this batch on, counted from 1. */
  refuseFrom = Infinity;
  /** Whether the refused batch was stored before the answer was lost. */
  storesRefused = false;

  post = async (samples: Sample[]): Promise<IngestResult> => {
    this.batches++;
    const refused = this.batches >= this.refuseFrom;
    let stored = 0;
    if (!refused || this.storesRefused) {
      for (const s of samples) {
        this.received.push(s.external_id);
        if (!this.ids.has(s.external_id)) stored++;
        this.ids.add(s.external_id);
      }
    }
    if (refused) throw new ApiError('Cut off.', 401, 'http_401');
    return {
      platform: 'health_connect',
      received: samples.length,
      stored,
      duplicates: samples.length - stored,
      rejected: [],
      stored_by_type: {},
      glucose_readings_added: 0,
      blood_pressure_added: 0,
    };
  };
}

function setUp(pageSize = 4) {
  const phone = new Phone(pageSize);
  for (let i = 0; i < 11; i++) phone.write('Steps', `s${i}`, START - i * 2.5 * DAY - MIN);
  // Several at the same moment, across a page and a batch edge.
  for (let i = 0; i < 6; i++) phone.write('Steps', `same${i}`, START - 12 * DAY);
  for (let i = 0; i < 5; i++) phone.write('Weight', `w${i}`, START - i * 5 * DAY - MIN);
  const server = new Server();
  const backend = memoryBackend();
  const storage = new HealthConnectStorage(backend);
  const run = (more: Partial<SyncOptions> = {}) =>
    runSync({
      reader: phone.reader,
      post: server.post,
      cursors: new HealthConnectStorage(backend),
      granted: new Set(phone.granted),
      now: () => phone.clock,
      maxSamples: 3,
      wait: async () => undefined,
      ...more,
    });
  const missing = () =>
    phone.records.map((r) => r.id).filter((id) => ![...server.ids].some((s) => s.startsWith(id)));
  return { phone, server, backend, storage, run, missing };
}

describe('a first sync that is interrupted', () => {
  async function batchesNeeded() {
    const { server, run } = setUp();
    await run();
    return server.batches;
  }

  it.each([
    ['before the server had it', false],
    ['after the server had it', true],
  ])('is complete after a cut at any batch, %s', async (_when, storesRefused) => {
    const total = await batchesNeeded();
    expect(total).toBeGreaterThan(6);
    for (let cut = 1; cut <= total; cut++) {
      const { phone, server, storage, run, missing } = setUp();
      server.refuseFrom = cut;
      server.storesRefused = storesRefused;
      expect((await run()).ok).toBe(false);

      // Meanwhile other apps write, some of it dated in the past.
      phone.clock += 2 * DAY;
      phone.write('Steps', `new${cut}`, phone.clock - MIN);
      phone.write('Steps', `late${cut}`, START - 1.1 * DAY);
      phone.write('Weight', `lateweight${cut}`, START - 20.3 * DAY);

      server.refuseFrom = Infinity;
      const second = await run();
      expect(second.ok).toBe(true);
      // What was accepted is not sent again, apart from the batch that was cut, records at the
      // very same moment, and the three late ones, which are also among the changes.
      expect(server.received.length).toBeLessThanOrEqual(phone.records.length + 3 + 3 + 3);
      await run();
      expect(missing()).toEqual([]);
      expect((await storage.get('Steps'))?.pending).toBeUndefined();
    }
  });

  it('is complete when the app dies between the answer and saving its place', async () => {
    const total = await batchesNeeded();
    for (let cut = 1; cut <= total; cut++) {
      const { storage, run, missing } = setUp();
      let saves = 0;
      const cursors = {
        get: (t: HcRecordType) => storage.get(t),
        set: async (t: HcRecordType, c: Parameters<typeof storage.set>[1]) => {
          if (++saves >= cut) throw new Error('Killed');
          await storage.set(t, c);
        },
      };
      expect((await run({ cursors })).ok).toBe(false);
      await run();
      expect(missing()).toEqual([]);
    }
  });

  it('gets there even when every run manages only a few batches', async () => {
    const { server, run, missing } = setUp();
    let runs = 0;
    for (let ok = false; !ok && runs < 60; runs++) {
      // Enough to get past the six records at one moment, which cannot be told apart by time.
      server.batches = 0;
      server.refuseFrom = 4;
      ok = (await run()).ok;
    }
    expect(missing()).toEqual([]);
    expect(runs).toBeLessThan(20);
  });

  it('keeps the changes token it took before it began', async () => {
    const { phone, server, storage, run } = setUp();
    server.refuseFrom = 3;
    await run();
    const half = await storage.get('Steps');
    expect(half).toMatchObject({ syncedAt: START, pending: { mode: 'backfill' } });
    phone.clock += DAY;
    const taken = phone.tokensTaken;
    server.refuseFrom = 4;
    server.batches = 2;
    await run();
    expect(phone.tokensTaken).toBe(taken);
    expect(await storage.get('Steps')).toMatchObject({ token: half!.token, syncedAt: START });
  });

  it('brings records written while it reads', async () => {
    const { phone, server, run, missing } = setUp();
    let n = 0;
    phone.beforeRead = () => {
      phone.clock += 1000;
      if (n < 20) phone.write('Steps', `during${n++}`, START - (n % 9) * DAY);
    };
    server.refuseFrom = 3;
    await run();
    server.refuseFrom = Infinity;
    await run();
    phone.beforeRead = undefined;
    await run();
    expect(missing()).toEqual([]);
  });

  it('keeps every sample of a record that gives several', async () => {
    const { phone, server, run } = setUp();
    phone.granted = new Set(['HeartRate']);
    for (let i = 0; i < 5; i++) phone.write('HeartRate', `hr${i}`, START - i * DAY - DAY);
    for (let cut = 1; cut <= 5; cut++) {
      server.batches = 0;
      server.refuseFrom = cut;
      await run({ maxSamples: 4 });
    }
    server.refuseFrom = Infinity;
    await run({ maxSamples: 4 });
    expect([...server.ids].filter((id) => id.startsWith('hr'))).toHaveLength(15);
  });

  it('never holds more than a page of records, and reads each page once', async () => {
    const { phone, run } = setUp(4);
    await run();
    expect(phone.reads.filter((r) => r.type === 'Steps')).toHaveLength(Math.ceil(17 / 4));
  });
});

describe('what can change halfway', () => {
  async function half(opts: Partial<SyncOptions> = {}) {
    const s = setUp();
    s.server.refuseFrom = 3;
    await s.run(opts);
    s.server.refuseFrom = Infinity;
    expect((await s.storage.get('Steps'))?.pending).toBeDefined();
    return s;
  }

  it('the token expired: finishes the backfill, then reads since the token was taken', async () => {
    const { phone, run, missing, storage } = await half();
    phone.clock += 20 * DAY;
    phone.write('Steps', 'middle', phone.clock - MIN);
    phone.clock += 15 * DAY;
    phone.write('Steps', 'latest', phone.clock - MIN);
    const report = await run({ backfillDays: 90 });
    expect(report.ok).toBe(true);
    expect(missing()).toEqual([]);
    expect((await storage.get('Steps'))?.pending).toBeUndefined();
  });

  it('reading again after an expired token can itself be interrupted', async () => {
    for (let cut = 1; cut <= 5; cut++) {
      const { phone, server, run, missing } = setUp();
      await run();
      phone.clock += 10 * DAY;
      for (let i = 0; i < 9; i++) phone.write('Steps', `gap${i}`, START + i * DAY + MIN);
      phone.clock += 21 * DAY;
      server.batches = 0;
      server.refuseFrom = cut;
      await run({ backfillDays: 90 });
      server.refuseFrom = Infinity;
      phone.clock += 3 * DAY;
      await run({ backfillDays: 90 });
      expect(missing()).toEqual([]);
    }
  });

  it('a permission removed: the others go on, and it carries on when allowed again', async () => {
    const { phone, server, storage, run, missing } = await half();
    const place = await storage.get('Steps');
    phone.granted.delete('Steps');
    expect((await run()).ok).toBe(true);
    expect(server.ids.has('w4')).toBe(true);
    expect(await storage.get('Steps')).toEqual(place);
    phone.granted.add('Steps');
    expect((await run()).ok).toBe(true);
    expect(missing()).toEqual([]);
  });

  it('a permission removed during the run: says so, keeps its place', async () => {
    const { phone, server, storage, run, missing } = setUp();
    let reads = 0;
    phone.beforeRead = () => {
      if (++reads === 2) phone.granted.delete('Steps');
    };
    const report = await run();
    expect(report.ok).toBe(false);
    expect(report.byType.Steps).toMatchObject({ error: 'SecurityException' });
    expect(report.byType.Steps!.sent).toBeGreaterThan(0);
    expect(server.ids.has('w4')).toBe(true);
    expect((await storage.get('Steps'))?.pending).toBeDefined();
    phone.beforeRead = undefined;
    phone.granted.add('Steps');
    await run();
    expect(missing()).toEqual([]);
  });

  it('a permission added: the new type gets its own backfill', async () => {
    const { phone, server, run } = await half();
    phone.granted.add('HeartRate');
    phone.write('HeartRate', 'hr', START - 25 * DAY);
    await run();
    expect([...server.ids].filter((id) => id.startsWith('hr'))).toHaveLength(3);
  });

  it('a longer backfill: reaches the older records too', async () => {
    const { phone, run, missing } = await half({ backfillDays: 30 });
    phone.write('Steps', 'old', START - 80 * DAY);
    phone.log.pop(); // it was there all along
    await run({ backfillDays: 90 });
    expect(missing()).toEqual([]);
  });

  it('a shorter backfill: stops there', async () => {
    const { phone, server, storage, run } = await half({ backfillDays: 90 });
    phone.write('Steps', 'old', START - 80 * DAY);
    phone.log.pop();
    await run({ backfillDays: 30 });
    expect(server.ids.has('old')).toBe(false);
    expect((await storage.get('Steps'))?.pending).toBeUndefined();
  });

  it('a damaged place: starts that type over rather than skip what was not sent', async () => {
    for (const pending of [
      '"x"',
      'null',
      '{}',
      '{"mode":"backfill"}',
      '{"mode":"window","before":5}',
    ]) {
      const { backend, run, missing } = await half();
      const token = (await new HealthConnectStorage(backend).get('Steps'))!.token;
      await backend.setItem(
        'healthsync.hc.cursor.Steps',
        `{"token":"${token}","syncedAt":${START},"pending":${pending}}`,
      );
      await run();
      expect(missing()).toEqual([]);
    }
  });
});

it('an app update: a cursor saved by 0.2.3 goes on with changes only', async () => {
  const { phone, server, backend, run } = setUp();
  const { nextToken } = await phone.reader.getChanges('Steps');
  for (const type of ['Steps', 'Weight']) {
    await backend.setItem(
      `healthsync.hc.cursor.${type}`,
      JSON.stringify({ token: nextToken, syncedAt: START }),
    );
  }
  phone.clock += DAY;
  phone.write('Steps', 'after', phone.clock - MIN);
  await run();
  expect(phone.reads).toEqual([]);
  expect(server.received).toEqual(['after']);
});

it('many changes: a cut keeps the pages already accepted', async () => {
  const { phone, server, run, missing } = setUp();
  await run();
  for (let i = 0; i < 12; i++) phone.write('Steps', `c${i}`, START - i * MIN);
  server.received = [];
  server.batches = 0;
  server.refuseFrom = 5;
  await run();
  server.refuseFrom = Infinity;
  await run();
  expect(missing()).toEqual([]);
  expect(server.received.length).toBeLessThanOrEqual(12 + 4);
});

it('stops when asked, keeps its place, and says there is more', async () => {
  const { server, run, missing } = setUp();
  const report = await run({ shouldStop: () => server.batches >= 2 });
  expect(report).toMatchObject({ ok: true, more: true, batches: 2 });
  expect(await run()).toMatchObject({ ok: true });
  expect(missing()).toEqual([]);
});

it('reports which kind of data is being sent', async () => {
  const { run } = setUp();
  const seen: string[] = [];
  await run({ onProgress: (sent, type) => seen.push(`${type} ${sent}`) });
  expect(seen[0]).toBe('Steps 0');
  expect(seen).toContain('Weight 17');
  expect(seen.at(-1)).toBe('Weight 22');
});
