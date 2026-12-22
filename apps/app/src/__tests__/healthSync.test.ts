import { ApiError } from '@/api/client';
import { memoryBackend } from '@/auth/tokenStore';
import { toBatches, utf8Length } from '@/health/batch';
import type { HcRecordType } from '@/health/catalog';
import {
  runSync,
  type Cursor,
  type CursorStore,
  type HealthConnectReader,
  type IngestResult,
} from '@/health/engine';
import type { Sample } from '@/health/mapping';
import type { AnyRecord } from '@/health/records';
import { HealthConnectStorage } from '@/health/storage';

const DAY = 24 * 60 * 60 * 1000;
const NOW = Date.UTC(2026, 11, 8, 12, 0);

function sample(i: number, extra = ''): Sample {
  return {
    type: 'steps',
    external_id: `id-${i}${extra}`,
    start: '2026-12-05T09:00:00-05:00',
    end: '2026-12-05T09:10:00-05:00',
    value: i,
    unit: 'count',
  };
}

describe('toBatches', () => {
  it('splits by count', () => {
    const batches = toBatches(
      Array.from({ length: 2500 }, (_, i) => sample(i)),
      1000,
    );
    expect(batches.map((b) => b.length)).toEqual([1000, 1000, 500]);
  });

  it('splits by size, keeping order and every sample', () => {
    const all = Array.from({ length: 50 }, (_, i) => sample(i, 'x'.repeat(100)));
    const size = utf8Length(JSON.stringify(all[0])) + 1;
    const batches = toBatches(all, 1000, size * 10);
    expect(batches.length).toBeGreaterThanOrEqual(5);
    expect(batches.flat()).toEqual(all);
    for (const b of batches) expect(utf8Length(JSON.stringify(b))).toBeLessThanOrEqual(size * 10);
  });

  it('returns nothing for nothing', () => {
    expect(toBatches([])).toEqual([]);
  });

  it('counts UTF-8 bytes', () => {
    expect(utf8Length('abc')).toBe(3);
    expect(utf8Length('é')).toBe(2);
    expect(utf8Length('€')).toBe(3);
    expect(utf8Length('😀')).toBe(4);
  });
});

function steps(id: string, day: number): AnyRecord {
  const start = NOW - day * DAY;
  return {
    startTime: new Date(start).toISOString(),
    endTime: new Date(start + 600_000).toISOString(),
    startZoneOffset: { totalSeconds: 0 },
    count: 100,
    metadata: { id, dataOrigin: 'com.example.tracker' },
  };
}

function accepted(samples: Sample[]): IngestResult {
  return {
    platform: 'health_connect',
    received: samples.length,
    stored: samples.length,
    duplicates: 0,
    rejected: [],
    stored_by_type: {},
    glucose_readings_added: 0,
    blood_pressure_added: 0,
  };
}

class MemoryCursors implements CursorStore {
  map = new Map<HcRecordType, Cursor>();
  async get(type: HcRecordType) {
    return this.map.get(type) ?? null;
  }
  async set(type: HcRecordType, cursor: Cursor) {
    this.map.set(type, cursor);
  }
}

function fakeReader(opts: {
  window?: AnyRecord[];
  changes?: AnyRecord[][];
  expired?: boolean;
  failRead?: boolean;
}) {
  let tokenN = 0;
  let changePage = 0;
  const reader: HealthConnectReader = {
    readRecords: jest.fn(async (_type: HcRecordType, startMs: number, endMs: number) => {
      if (opts.failRead) throw new Error('SecurityException');
      const records = (opts.window ?? []).filter((r) => {
        const t = Date.parse(r.startTime as string);
        return t >= startMs && t < endMs;
      });
      return { records };
    }),
    getChanges: jest.fn(async (_type: HcRecordType, token?: string) => {
      if (!token)
        return {
          upserted: [],
          deleted: 0,
          nextToken: `t${++tokenN}`,
          expired: false,
          hasMore: false,
        };
      if (opts.expired)
        return { upserted: [], deleted: 0, nextToken: '', expired: true, hasMore: false };
      const pages = opts.changes ?? [[]];
      const page = pages[changePage] ?? [];
      changePage += 1;
      return {
        upserted: page,
        deleted: 1,
        nextToken: `${token}+${changePage}`,
        expired: false,
        hasMore: changePage < pages.length,
      };
    }),
    workoutTotals: jest.fn(async () => ({})),
  };
  return reader;
}

function fakePost() {
  const seen = new Set<string>();
  const calls: Sample[][] = [];
  const post = jest.fn(async (samples: Sample[]): Promise<IngestResult> => {
    calls.push(samples);
    let stored = 0;
    let duplicates = 0;
    for (const s of samples) {
      if (seen.has(s.external_id)) duplicates++;
      else {
        seen.add(s.external_id);
        stored++;
      }
    }
    return {
      platform: 'health_connect',
      received: samples.length,
      stored,
      duplicates,
      rejected: [],
      stored_by_type: {},
      glucose_readings_added: 0,
      blood_pressure_added: 0,
    };
  });
  return { post, calls, seen };
}

const granted = new Set<HcRecordType>(['Steps']);

describe('runSync', () => {
  it('backfills 30 days on the first run, then saves a changes token', async () => {
    const reader = fakeReader({ window: [steps('a', 1), steps('b', 29), steps('old', 45)] });
    const { post, calls } = fakePost();
    const cursors = new MemoryCursors();
    const report = await runSync({ reader, post, cursors, granted, now: () => NOW });
    expect(report.ok).toBe(true);
    expect(calls.flat().map((s) => s.external_id)).toEqual(['a', 'b']);
    expect(report.byType.Steps).toMatchObject({ mode: 'backfill', sent: 2, stored: 2 });
    expect(cursors.map.get('Steps')).toEqual({ token: 't1', syncedAt: NOW });
  });

  it('reads 90 days when asked (the history permission)', async () => {
    const reader = fakeReader({ window: [steps('a', 1), steps('old', 45), steps('older', 95)] });
    const { post, calls } = fakePost();
    await runSync({
      reader,
      post,
      cursors: new MemoryCursors(),
      granted,
      backfillDays: 90,
      now: () => NOW,
    });
    expect(calls.flat().map((s) => s.external_id)).toEqual(['a', 'old']);
  });

  it('after the first run sends only changes, following every page', async () => {
    const reader = fakeReader({ changes: [[steps('n1', 0)], [steps('n2', 0)]] });
    const { post, calls } = fakePost();
    const cursors = new MemoryCursors();
    cursors.map.set('Steps', { token: 'tok', syncedAt: NOW - DAY });
    const report = await runSync({ reader, post, cursors, granted, now: () => NOW });
    expect(reader.readRecords).not.toHaveBeenCalled();
    expect(calls.flat().map((s) => s.external_id)).toEqual(['n1', 'n2']);
    expect(report.byType.Steps).toMatchObject({ mode: 'changes', deletedSkipped: 2 });
    expect(cursors.map.get('Steps')?.token).toBe('tok+1+2');
  });

  it('reads a window again when the token has expired', async () => {
    const reader = fakeReader({
      expired: true,
      window: [steps('recent', 0.5), steps('since', 3), steps('before', 10)],
    });
    const { post, calls } = fakePost();
    const cursors = new MemoryCursors();
    cursors.map.set('Steps', { token: 'stale', syncedAt: NOW - 3.5 * DAY });
    const report = await runSync({ reader, post, cursors, granted, now: () => NOW });
    // From a day before the last sync.
    expect(
      calls
        .flat()
        .map((s) => s.external_id)
        .sort(),
    ).toEqual(['recent', 'since']);
    expect(report.byType.Steps?.mode).toBe('window');
    expect(cursors.map.get('Steps')?.token).toBe('t1');
  });

  it('keeps the cursor when the post fails, and the retry is safe', async () => {
    const window = [steps('a', 1), steps('b', 2)];
    const cursors = new MemoryCursors();
    const server = fakePost();
    const failing = jest.fn(async (samples: Sample[]) => {
      await server.post(samples); // the server stored it, but the answer never arrived
      throw new Error('Could not reach the healthsync server.');
    });
    const first = await runSync({
      reader: fakeReader({ window }),
      post: failing,
      cursors,
      granted,
      now: () => NOW,
    });
    expect(first.ok).toBe(false);
    expect(first.error).toMatch(/Could not reach/);
    expect(cursors.map.has('Steps')).toBe(false);

    const second = await runSync({
      reader: fakeReader({ window }),
      post: server.post,
      cursors,
      granted,
      now: () => NOW + 1000,
    });
    expect(second.ok).toBe(true);
    expect(second).toMatchObject({ sent: 2, stored: 0, duplicates: 2 });
    expect(server.seen.size).toBe(2);
    expect(cursors.map.get('Steps')?.token).toBeTruthy();
  });

  describe('when the connection drops', () => {
    const offline = () => new ApiError('Could not reach the healthsync server.', 0, 'offline');

    async function run(failures: (() => Error)[], waits: number[] = []) {
      const sent: string[][] = [];
      let calls = 0;
      const report = await runSync({
        reader: fakeReader({ window: [steps('a', 1), steps('b', 2), steps('c', 3)] }),
        cursors: new MemoryCursors(),
        granted: new Set<HcRecordType>(['Steps']),
        now: () => NOW,
        maxSamples: 1,
        wait: async (ms) => {
          waits.push(ms);
        },
        post: async (samples) => {
          const failure = calls++ >= 1 ? failures.shift() : undefined;
          if (failure) throw failure();
          sent.push(samples.map((x) => x.external_id));
          return accepted(samples);
        },
      });
      return { report, sent, waits, calls };
    }

    it('sends the same batch again after a pause and finishes', async () => {
      const { report, sent, waits } = await run([offline, offline]);
      expect(report).toMatchObject({ ok: true, batches: 3, stored: 3 });
      expect(sent.flat()).toHaveLength(3);
      expect(waits).toHaveLength(2);
      expect(waits[1]!).toBeGreaterThan(waits[0]!);
    });

    it('tries again when the server is briefly unavailable', async () => {
      const { report } = await run([() => new ApiError('Busy', 503, 'http_503')]);
      expect(report.ok).toBe(true);
    });

    it('gives up in the end, and says what was sent is safe', async () => {
      const { report } = await run(Array.from({ length: 50 }, () => offline));
      expect(report).toMatchObject({ ok: false, stored: 1 });
      expect(report.error).toBe(
        'The connection dropped partway. What was sent is saved, and the next sync carries on.',
      );
    });

    it('does not repeat a request the server refused', async () => {
      const { report, calls } = await run([() => new ApiError('Sign in again.', 401, 'http_401')]);
      expect(report).toMatchObject({ ok: false, error: 'Sign in again.' });
      expect(calls).toBe(2);
    });
  });

  it('sends one empty batch when there is nothing new', async () => {
    const reader = fakeReader({ changes: [[]] });
    const { post, calls } = fakePost();
    const cursors = new MemoryCursors();
    cursors.map.set('Steps', { token: 'tok', syncedAt: NOW - DAY });
    const report = await runSync({ reader, post, cursors, granted, now: () => NOW });
    expect(calls).toEqual([[]]);
    expect(report).toMatchObject({ ok: true, batches: 1, sent: 0 });
  });

  it('skips types not allowed, and a type that cannot be read does not stop the others', async () => {
    const reader = fakeReader({ failRead: true });
    const { post } = fakePost();
    const cursors = new MemoryCursors();
    const report = await runSync({
      reader,
      post,
      cursors,
      granted: new Set<HcRecordType>(['Steps', 'Weight']),
      now: () => NOW,
    });
    expect(Object.keys(report.byType).sort()).toEqual(['Steps', 'Weight']);
    expect(report.byType.Steps?.error).toBe('SecurityException');
    expect(report.ok).toBe(false);
    expect(report.error).toMatch(/2 types/);
    expect(cursors.map.size).toBe(0);
    expect(post).toHaveBeenCalledWith([]); // the light still turns green
  });

  it('posts large reads in batches under the limits', async () => {
    const window = Array.from({ length: 25 }, (_, i) => steps(`s${i}`, 1));
    const { post, calls } = fakePost();
    await runSync({
      reader: fakeReader({ window }),
      post,
      cursors: new MemoryCursors(),
      granted,
      maxSamples: 10,
      now: () => NOW,
    });
    expect(calls.map((c) => c.length)).toEqual([10, 10, 5]);
  });

  it('fills workouts with their totals', async () => {
    const reader = fakeReader({
      window: [
        {
          startTime: new Date(NOW - DAY).toISOString(),
          endTime: new Date(NOW - DAY + 2_400_000).toISOString(),
          exerciseType: 79,
          metadata: { id: 'w1' },
        },
      ],
    });
    (reader.workoutTotals as jest.Mock).mockResolvedValue({
      energyKcal: 200,
      distanceMeters: 3000,
    });
    const { post, calls } = fakePost();
    await runSync({
      reader,
      post,
      cursors: new MemoryCursors(),
      granted: new Set<HcRecordType>(['ExerciseSession', 'Distance']),
      now: () => NOW,
    });
    expect(calls[0]?.[0]).toMatchObject({
      activity: 'walking',
      values: { energy: 200, distance: 3 },
    });
  });
});

describe('workouts that carry their own totals', () => {
  it('does not ask the reader for totals a workout already has', async () => {
    const reader = fakeReader({
      window: [
        {
          startTime: new Date(NOW - DAY).toISOString(),
          endTime: new Date(NOW - DAY + 2_400_000).toISOString(),
          exerciseType: 0,
          activity: 'running',
          totals: { energyKcal: 300, distanceMeters: 5000 },
          metadata: { id: 'w2' },
        },
      ],
    });
    const { post, calls } = fakePost();
    await runSync({
      reader,
      post,
      cursors: new MemoryCursors(),
      granted: new Set<HcRecordType>(['ExerciseSession', 'Distance']),
      now: () => NOW,
    });
    expect(reader.workoutTotals).not.toHaveBeenCalled();
    expect(calls[0]?.[0]).toMatchObject({ values: { energy: 300, distance: 5 } });
  });

  it('names the source in the unreadable-data message', async () => {
    const reader = fakeReader({ failRead: true });
    const { post } = fakePost();
    const report = await runSync({
      reader,
      post,
      cursors: new MemoryCursors(),
      granted: new Set<HcRecordType>(['Steps']),
      now: () => NOW,
      sourceName: 'Apple Health',
    });
    expect(report.error).toBe(
      'Some data could not be read from Apple Health (1 type). It will be tried again next time.',
    );
  });
});

describe('HealthConnectStorage', () => {
  it('keeps cursors, the switch and the report, and forgets them on reset', async () => {
    const storage = new HealthConnectStorage(memoryBackend());
    expect(await storage.isEnabled()).toBe(false);
    await storage.setEnabled(true);
    await storage.set('Steps', { token: 'abc', syncedAt: 5 });
    await storage.saveReport({
      startedAt: 1,
      finishedAt: 2,
      ok: true,
      batches: 1,
      sent: 0,
      stored: 0,
      duplicates: 0,
      rejected: 0,
      byType: {
        Steps: {
          sent: 0,
          stored: 0,
          duplicates: 0,
          rejected: 0,
          deletedSkipped: 0,
          mode: 'changes',
        },
      },
    });
    expect(await storage.isEnabled()).toBe(true);
    expect(await storage.get('Steps')).toEqual({ token: 'abc', syncedAt: 5 });
    // Types with nothing to report are left out to keep the value small.
    expect((await storage.lastReport())?.byType).toEqual({});
    await storage.reset();
    expect(await storage.isEnabled()).toBe(false);
    expect(await storage.get('Steps')).toBeNull();
    expect(await storage.lastReport()).toBeNull();
  });

  it('reads a damaged cursor as none', async () => {
    const backend = memoryBackend();
    await backend.setItem('healthsync.hc.cursor.Steps', '{not json');
    expect(await new HealthConnectStorage(backend).get('Steps')).toBeNull();
  });
});
