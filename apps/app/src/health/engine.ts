import { ApiError } from '@/api/client';
import type { components } from '@/api/schema';

import { toBatches } from './batch';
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
  /** One page of records whose time falls in [startMs, endMs). */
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
  /** When the last successful sync of this type ran, in ms since the epoch. */
  syncedAt: number;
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
  now?: () => number;
  maxSamples?: number;
  maxBytes?: number;
  /** Called after each batch the server has accepted, with how many samples went so far. */
  onProgress?: (sent: number) => void;
  /** Pause between tries. Tests replace it. */
  wait?: (ms: number) => Promise<void>;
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

/** A failure posting to the server stops the whole run. Reading failures only skip that type. */
class PostFailed extends Error {}

function message(err: unknown): string {
  return err instanceof Error && err.message ? err.message : 'Something went wrong.';
}

/** The record types that are sent on their own, in the order they are synced. */
export const SYNCED_TYPES: readonly HcRecordType[] = HC_DATA_TYPES.filter((t) => t.sent).map(
  (t) => t.recordType,
);

async function readWindow(
  reader: HealthConnectReader,
  type: HcRecordType,
  startMs: number,
  endMs: number,
): Promise<AnyRecord[]> {
  const records: AnyRecord[] = [];
  let pageToken: string | undefined;
  // Health Connect pages at most 5,000 records; the guard stops a token that never ends.
  for (let page = 0; page < 1000; page++) {
    const res = await reader.readRecords(type, startMs, endMs, pageToken);
    records.push(...res.records);
    if (!res.pageToken || res.pageToken === pageToken) break;
    pageToken = res.pageToken;
  }
  return records;
}

async function toSamples(
  reader: HealthConnectReader,
  type: HcRecordType,
  records: AnyRecord[],
  granted: ReadonlySet<HcRecordType>,
): Promise<Sample[]> {
  const canTotal =
    granted.has('Distance') ||
    granted.has('ActiveCaloriesBurned') ||
    granted.has('TotalCaloriesBurned');
  const samples: Sample[] = [];
  for (const record of records) {
    let totals: WorkoutTotals | undefined;
    if (type === 'ExerciseSession' && canTotal && record.startTime && record.endTime) {
      try {
        totals = await reader.workoutTotals(record.startTime, record.endTime);
      } catch {
        totals = undefined; // send the workout without them
      }
    }
    samples.push(...mapRecord(type, record, totals));
  }
  return samples;
}

/**
 * Collect what is new for one type: the backfill on the first run, the changes since the token
 * after that, or a window read again when the token has expired. The new token is taken before
 * reading, so a record written during the read is not missed (it may come twice, which the server
 * ignores).
 */
async function collect(
  opts: SyncOptions,
  type: HcRecordType,
  cursor: Cursor | null,
  now: number,
): Promise<{ records: AnyRecord[]; deleted: number; nextToken: string; mode: TypeReport['mode'] }> {
  const { reader } = opts;
  const backfillMs = (opts.backfillDays ?? BACKFILL_DAYS) * DAY_MS;
  if (cursor?.token) {
    const records: AnyRecord[] = [];
    let deleted = 0;
    let token = cursor.token;
    for (let page = 0; page < 1000; page++) {
      const res = await reader.getChanges(type, token);
      if (res.expired) {
        const fresh = await reader.getChanges(type);
        const start = Math.max(now - backfillMs, cursor.syncedAt - WINDOW_OVERLAP_MS);
        return {
          records: await readWindow(reader, type, start, now),
          deleted: 0,
          nextToken: fresh.nextToken,
          mode: 'window',
        };
      }
      records.push(...res.upserted);
      deleted += res.deleted;
      token = res.nextToken;
      if (!res.hasMore) break;
    }
    return { records, deleted, nextToken: token, mode: 'changes' };
  }
  const fresh = await reader.getChanges(type);
  return {
    records: await readWindow(reader, type, now - backfillMs, now),
    deleted: 0,
    nextToken: fresh.nextToken,
    mode: 'backfill',
  };
}

/**
 * One sync run. For each allowed type: collect what is new, map it to ingest samples, post it in
 * batches under the server's limits, and only then move that type's cursor on. A failed post
 * leaves the cursor where it was, so the next run sends the same records again; the server
 * ignores samples it already has (by external id), so that is safe. A run with nothing new still
 * sends one empty batch, which keeps the status light green.
 */
export async function runSync(opts: SyncOptions): Promise<SyncReport> {
  const now = opts.now ?? Date.now;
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

  const send = async (samples: Sample[], into?: TypeReport) => {
    let result: IngestResult | undefined;
    for (let tries = 0; !result; tries++) {
      try {
        result = await opts.post(samples);
      } catch (err) {
        const ms = worthRetrying(err) ? RETRY_WAITS_MS[tries] : undefined;
        if (ms === undefined) {
          const dropped = err instanceof ApiError && err.status === 0 && report.sent > 0;
          throw new PostFailed(dropped ? DROPPED_MESSAGE : message(err));
        }
        await (opts.wait ?? pause)(ms);
      }
    }
    report.batches += 1;
    report.sent += samples.length;
    opts.onProgress?.(report.sent);
    report.stored += result.stored;
    report.duplicates += result.duplicates;
    report.rejected += result.rejected.length;
    if (into) {
      into.sent += samples.length;
      into.stored += result.stored;
      into.duplicates += result.duplicates;
      into.rejected += result.rejected.length;
    }
  };

  try {
    for (const type of SYNCED_TYPES) {
      if (!opts.granted.has(type)) continue;
      const startedAt = now();
      const cursor = await opts.cursors.get(type);
      let collected: Awaited<ReturnType<typeof collect>>;
      let samples: Sample[];
      try {
        collected = await collect(opts, type, cursor, startedAt);
        samples = await toSamples(opts.reader, type, collected.records, opts.granted);
      } catch (err) {
        // Reading this type failed (often a permission taken back). Try again next run.
        report.byType[type] = {
          sent: 0,
          stored: 0,
          duplicates: 0,
          rejected: 0,
          deletedSkipped: 0,
          mode: cursor?.token ? 'changes' : 'backfill',
          error: message(err),
        };
        continue;
      }
      const typeReport: TypeReport = {
        sent: 0,
        stored: 0,
        duplicates: 0,
        rejected: 0,
        deletedSkipped: collected.deleted,
        mode: collected.mode,
      };
      report.byType[type] = typeReport;
      for (const batch of toBatches(samples, opts.maxSamples, opts.maxBytes)) {
        await send(batch, typeReport);
      }
      await opts.cursors.set(type, { token: collected.nextToken, syncedAt: startedAt });
    }
    if (report.batches === 0) await send([]);
  } catch (err) {
    report.ok = false;
    report.error = err instanceof PostFailed ? err.message : message(err);
  }

  const typeErrors = Object.values(report.byType).filter((t) => t?.error);
  if (report.ok && typeErrors.length) {
    report.ok = false;
    report.error = `Some data could not be read from Health Connect (${typeErrors.length} ${
      typeErrors.length === 1 ? 'type' : 'types'
    }). It will be tried again next time.`;
  }
  report.finishedAt = now();
  return report;
}
