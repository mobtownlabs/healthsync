import { ApiError } from '@/api/client';
import type { components } from '@/api/schema';

import { BATCH_MAX_SAMPLES, toBatches } from './batch';
import { HC_DATA_TYPES, type HcRecordType } from './catalog';
import { mapRecord, type Sample } from './mapping';
import type { AnyRecord, WorkoutTotals } from './records';

export type IngestResult = components['schemas']['IngestResult'];

const DAY_MS = 24 * 60 * 60 * 1000;

/** The first sync reads this far back. Health Connect itself allows 30 days without the history permission. */
export const BACKFILL_DAYS = 30;
export const BACKFILL_DAYS_WITH_HISTORY = 90;
/** When a changes token has expired, read again from a day before the last sync. */
export const WINDOW_OVERLAP_MS = DAY_MS;

/** What the engine needs from Health Connect. src/health/native.android.ts provides it. */
export interface HealthConnectReader {
  /** One page of records whose start time falls in [startMs, endMs), the newest first. */
  readRecords(
    type: HcRecordType,
    startMs: number,
    endMs: number,
    pageToken?: string,
  ): Promise<{ records: AnyRecord[]; pageToken?: string }>;
  /**
   * Records added or changed since the token. Without a token, Health Connect makes a new one and
   * nothing comes back but nextToken.
   */
  getChanges(
    type: HcRecordType,
    token?: string,
  ): Promise<{
    upserted: AnyRecord[];
    deleted: number;
    nextToken: string;
    expired: boolean;
    hasMore: boolean;
  }>;
  /** A workout's distance and energy, from the Distance and calories records during it. */
  workoutTotals(startTime: string, endTime: string): Promise<WorkoutTotals>;
}

/** Where each type's sync stands. Stored on the phone, one entry per record type. */
export type Cursor = {
  /** Health Connect's changes token: the next sync asks only for what changed after it. */
  token: string | null;
  /**
   * When the last successful sync of this type ran, in ms since the epoch. While `pending` is
   * there, when the token was taken.
   */
  syncedAt: number;
  /** A read back in time that is not finished. Nothing here means it is done. */
  pending?: Pending;
};

/**
 * How far a read back in time has come. It goes from the newest record to the oldest, so one time
 * says it all: everything that starts at `before` or later is on the server.
 */
export type Pending = {
  /** backfill: the first read; window: read again because a token had expired. */
  mode: 'backfill' | 'window';
  before: number;
  /** Where a window ends. A backfill ends its length before syncedAt, so the length can change. */
  from?: number;
};

export interface CursorStore {
  get(type: HcRecordType): Promise<Cursor | null>;
  set(type: HcRecordType, cursor: Cursor): Promise<void>;
}

export type TypeReport = {
  /** Samples sent to the server. */
  sent: number;
  stored: number;
  duplicates: number;
  rejected: number;
  /** Records Health Connect says were deleted. The server cannot remove them yet. */
  deletedSkipped: number;
  /** backfill: the first read; changes: changes since the token; window: a token had expired. */
  mode: 'backfill' | 'changes' | 'window';
  error?: string;
};

export type SyncReport = {
  startedAt: number;
  finishedAt: number;
  ok: boolean;
  /** Why the run stopped, a sentence for the person. */
  error?: string;
  /** Stopped before everything was sent, because its time was up. The next run carries on. */
  more?: boolean;
  batches: number;
  sent: number;
  stored: number;
  duplicates: number;
  rejected: number;
  byType: Partial<Record<HcRecordType, TypeReport>>;
};

export type SyncOptions = {
  reader: HealthConnectReader;
  /** POST /api/v1/ingest. Throws when the server cannot be reached or answers with an error. */
  post: (samples: Sample[]) => Promise<IngestResult>;
  cursors: CursorStore;
  /** The record types the person allowed. Others are skipped. */
  granted: ReadonlySet<HcRecordType>;
  /** How far back the first sync reads. */
  backfillDays?: number;
  /** What the store is called in messages for the person. Default Health Connect. */
  sourceName?: string;
  now?: () => number;
  maxSamples?: number;
  maxBytes?: number;
  /**
   * Called before a type's first batch and after each batch the server has accepted, with how many
   * samples went so far and which type is being sent.
   */
  onProgress?: (sent: number, type: HcRecordType) => void;
  /** Pause between tries. */
  wait?: (ms: number) => Promise<void>;
  /** The pauses before a failed batch is tried again. None means it is not. A function is asked at each failure. */
  retryWaits?: readonly number[] | (() => readonly number[]);
  /** Asked before each batch. True ends the run there, and the next one carries on. */
  shouldStop?: () => boolean;
};

/**
 * A first sync is over a hundred requests, and phones drop connections. Each batch is tried again
 * after these pauses. Sending a batch twice is safe, the server ignores samples it already has.
 */
export const RETRY_WAITS_MS = [1_000, 3_000, 10_000, 30_000];

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** No answer, or a server that is busy or restarting. Anything else would only be refused again. */
function worthRetrying(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.status === 429 || err.status >= 500);
}

export const DROPPED_MESSAGE =
  'The connection dropped partway. What was sent is saved, and the next sync carries on.';

/**
 * A failure to send, or to save how far it came, stops the run. Reading failures only skip that
 * type, except a locked store (StoreLocked), which ends the run like running out of time.
 */
class RunFailed extends Error {}
/** shouldStop said so. */
class Stopped extends Error {}

/**
 * The reader cannot read the store right now: an iPhone that locks closes Apple Health to apps.
 * The run stops where it is, as when its time is up, and the next run carries on.
 */
export class StoreLocked extends Error {
  constructor() {
    super('The health store cannot be read while the phone is locked.');
    this.name = 'StoreLocked';
  }
}

function message(err: unknown): string {
  return err instanceof Error && err.message ? err.message : 'Something went wrong.';
}

/** The record types that are sent on their own, in the order they are synced. */
export const SYNCED_TYPES: readonly HcRecordType[] = HC_DATA_TYPES.filter((t) => t.sent).map(
  (t) => t.recordType,
);

/** The samples of one record. A workout also gets its distance and energy. */
async function toSamples(
  opts: SyncOptions,
  type: HcRecordType,
  record: AnyRecord,
): Promise<Sample[]> {
  const { reader, granted } = opts;
  const canTotal =
    granted.has('Distance') ||
    granted.has('ActiveCaloriesBurned') ||
    granted.has('TotalCaloriesBurned');
  let totals: WorkoutTotals | undefined;
  if (
    type === 'ExerciseSession' &&
    !record.totals &&
    canTotal &&
    record.startTime &&
    record.endTime
  ) {
    try {
      totals = await reader.workoutTotals(record.startTime, record.endTime);
    } catch (err) {
      if (err instanceof StoreLocked) throw err;
      totals = undefined; // send the workout without them
    }
  }
  return mapRecord(type, record, totals);
}

/** When a record starts. One without a time that can be read counts as the newest. */
function startOf(record: AnyRecord): number {
  const ms = Date.parse(record.startTime ?? record.time ?? '');
  return Number.isNaN(ms) ? Infinity : ms;
}

/**
 * Begin a read back in time. The token comes first, so a record written during the read is not
 * missed: it is among the changes after the token (it may come twice, which the server ignores).
 */
async function begin(
  opts: SyncOptions,
  type: HcRecordType,
  mode: Pending['mode'],
  from?: number,
): Promise<Cursor> {
  const now = opts.now ?? Date.now;
  const syncedAt = now();
  const fresh = await opts.reader.getChanges(type);
  return { token: fresh.nextToken, syncedAt, pending: { mode, before: now(), from } };
}

type Send = (samples: Sample[]) => Promise<void>;
type Save = (cursor: Cursor) => Promise<void>;

/**
 * Read back in time from where `cursor.pending` stands, newest first, a page at a time, and save
 * the place after each batch the server accepted. Returns the cursor with nothing pending.
 */
async function readBack(
  opts: SyncOptions,
  type: HcRecordType,
  cursor: Cursor,
  pending: Pending,
  send: Send,
  save: Save,
): Promise<Cursor> {
  const maxSamples = opts.maxSamples ?? BATCH_MAX_SAMPLES;
  const backfillMs = (opts.backfillDays ?? BACKFILL_DAYS) * DAY_MS;
  const from = pending.from ?? cursor.syncedAt - backfillMs;
  const done: Cursor = { token: cursor.token, syncedAt: cursor.syncedAt };
  // Read a day past the place and drop what was sent, so a record that lies across it cannot fall
  // out, however Health Connect treats one that ends after the range.
  const end = pending.before + WINDOW_OVERLAP_MS;

  let before = pending.before;
  let batch: Sample[] = [];
  const flush = async () => {
    if (!batch.length) return;
    for (const part of toBatches(batch, maxSamples, opts.maxBytes)) await send(part);
    batch = [];
    await save({ ...cursor, pending: { ...pending, before } });
  };

  let pageToken: string | undefined;
  while (from < pending.before) {
    const res = await opts.reader.readRecords(type, from, end, pageToken);
    const page = res.records
      .map((record) => ({ record, at: startOf(record) }))
      .filter(({ at }) => at === Infinity || at < pending.before)
      .sort((a, b) => (a.at === b.at ? 0 : b.at - a.at));
    for (const { record, at } of page) {
      const samples = await toSamples(opts, type, record);
      if (batch.length + samples.length > maxSamples) await flush();
      batch.push(...samples);
      // One past it, because the next record may start at the same moment.
      before = Math.min(before, at + 1);
    }
    await flush();
    if (!res.pageToken || res.pageToken === pageToken) break;
    pageToken = res.pageToken;
  }
  await save(done);
  return done;
}

/** Bring one type up to date: finish reading back in time, then send what changed since. */
async function syncType(
  opts: SyncOptions,
  type: HcRecordType,
  stored: Cursor | null,
  report: TypeReport,
  send: Send,
  save: Save,
): Promise<void> {
  const { reader } = opts;
  const now = opts.now ?? Date.now;
  let cursor = stored?.token ? stored : await begin(opts, type, 'backfill');
  if (cursor.pending) {
    cursor = await readBack(opts, type, cursor, cursor.pending, send, save);
    // Just begun, so what came since is for the next run. Carried on, it may be days' worth.
    if (cursor.token !== stored?.token) return;
  }

  let token = cursor.token as string;
  for (let page = 0; page < 1000; page++) {
    const startedAt = now();
    const res = await reader.getChanges(type, token);
    if (res.expired) {
      report.mode = 'window';
      const backfillMs = (opts.backfillDays ?? BACKFILL_DAYS) * DAY_MS;
      const from = Math.max(startedAt - backfillMs, cursor.syncedAt - WINDOW_OVERLAP_MS);
      const again = await begin(opts, type, 'window', from);
      await readBack(opts, type, again, again.pending as Pending, send, save);
      return;
    }
    const samples: Sample[] = [];
    for (const record of res.upserted) samples.push(...(await toSamples(opts, type, record)));
    for (const batch of toBatches(samples, opts.maxSamples, opts.maxBytes)) await send(batch);
    report.deletedSkipped += res.deleted;
    token = res.nextToken;
    // syncedAt moves only once every page is in, because an expired token reads again from there.
    await save({ token, syncedAt: res.hasMore ? cursor.syncedAt : startedAt });
    if (!res.hasMore) return;
  }
}

/**
 * One sync run. For each allowed type: read what is new, map it to ingest samples, post it in
 * batches under the server's limits, and move that type's cursor on after each accepted batch. A
 * run cut off anywhere carries on from there the next time. The batch under way may be sent again;
 * the server ignores samples it already has (by external id), so that is safe. A run with nothing
 * new still sends one empty batch, which keeps the status light green.
 */
export async function runSync(opts: SyncOptions): Promise<SyncReport> {
  const now = opts.now ?? Date.now;
  // A run may move to the background, so a function is asked again at each failure.
  const retryWaits = () =>
    (typeof opts.retryWaits === 'function' ? opts.retryWaits() : opts.retryWaits) ?? RETRY_WAITS_MS;
  const report: SyncReport = {
    startedAt: now(),
    finishedAt: 0,
    ok: true,
    batches: 0,
    sent: 0,
    stored: 0,
    duplicates: 0,
    rejected: 0,
    byType: {},
  };
  const checkTime = () => {
    if (opts.shouldStop?.()) throw new Stopped();
  };

  const send = async (samples: Sample[], type?: HcRecordType) => {
    const into = type && report.byType[type];
    if (type && !into?.sent) opts.onProgress?.(report.sent, type);
    let result: IngestResult | undefined;
    for (let tries = 0; !result; tries++) {
      try {
        result = await opts.post(samples);
      } catch (err) {
        const ms = worthRetrying(err) ? retryWaits()[tries] : undefined;
        if (ms === undefined) {
          const dropped = err instanceof ApiError && err.status === 0 && report.sent > 0;
          throw new RunFailed(dropped ? DROPPED_MESSAGE : message(err));
        }
        await (opts.wait ?? pause)(ms);
      }
    }
    report.batches += 1;
    report.sent += samples.length;
    report.stored += result.stored;
    report.duplicates += result.duplicates;
    report.rejected += result.rejected.length;
    if (into) {
      into.sent += samples.length;
      into.stored += result.stored;
      into.duplicates += result.duplicates;
      into.rejected += result.rejected.length;
    }
    if (type) opts.onProgress?.(report.sent, type);
  };

  try {
    for (const type of SYNCED_TYPES) {
      if (!opts.granted.has(type)) continue;
      checkTime();
      const stored = await opts.cursors.get(type);
      const typeReport: TypeReport = {
        sent: 0,
        stored: 0,
        duplicates: 0,
        rejected: 0,
        deletedSkipped: 0,
        mode: stored?.token ? (stored.pending?.mode ?? 'changes') : 'backfill',
      };
      report.byType[type] = typeReport;
      try {
        await syncType(
          opts,
          type,
          stored,
          typeReport,
          async (samples) => {
            checkTime();
            await send(samples, type);
          },
          async (cursor) => {
            try {
              await opts.cursors.set(type, cursor);
            } catch (err) {
              throw new RunFailed(message(err));
            }
          },
        );
      } catch (err) {
        if (err instanceof RunFailed || err instanceof Stopped) throw err;
        // Locked: the other types cannot be read either, so the run stops and the next one carries on.
        if (err instanceof StoreLocked) throw new Stopped();
        // Reading this type failed (often a permission taken back). Try again next run.
        typeReport.error = message(err);
      }
    }
    if (report.batches === 0) await send([]);
  } catch (err) {
    if (err instanceof Stopped) {
      report.more = true;
    } else {
      report.ok = false;
      report.error = message(err);
    }
  }

  const typeErrors = Object.values(report.byType).filter((t) => t?.error);
  if (report.ok && typeErrors.length) {
    report.ok = false;
    report.error = `Some data could not be read from ${opts.sourceName ?? 'Health Connect'} (${typeErrors.length} ${
      typeErrors.length === 1 ? 'type' : 'types'
    }). It will be tried again next time.`;
  }
  report.finishedAt = now();
  return report;
}
