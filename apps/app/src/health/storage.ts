import type { KeyValueBackend } from '@/auth/tokenStore';

import {
  SYNCED_TYPES,
  type Cursor,
  type CursorStore,
  type Pending,
  type SyncReport,
} from './engine';
import type { HcRecordType } from './catalog';

const PREFIX = 'healthsync.hc';
const ENABLED_KEY = `${PREFIX}.enabled`;
const REPORT_KEY = `${PREFIX}.lastReport`;
/** The account (its id) whose phone health data this is. */
const OWNER_KEY = `${PREFIX}.owner`;
const cursorKey = (type: HcRecordType) => `${PREFIX}.cursor.${type}`;

const isTime = (value: unknown): value is number => Number.isFinite(value);

function isPending(value: unknown): value is Pending {
  const p = value as Partial<Pending> | null;
  if (!p || !isTime(p.before)) return false;
  return p.mode === 'backfill' || (p.mode === 'window' && isTime(p.from));
}

/**
 * Versions up to 0.2.3 saved only token and syncedAt, once a type was done, and that still reads
 * as done. When the unfinished part is damaged the whole cursor is dropped and the type starts
 * over, because without it the cursor would claim that everything was sent.
 */
function parseCursor(raw: string | null): Cursor | null {
  if (!raw) return null;
  try {
    const c = JSON.parse(raw) as Partial<Cursor>;
    const cursor: Cursor = {
      token: typeof c.token === 'string' && c.token ? c.token : null,
      syncedAt: isTime(c.syncedAt) ? c.syncedAt : 0,
    };
    if (c.pending === undefined) return cursor;
    if (!isPending(c.pending) || !isTime(c.syncedAt)) return null;
    return { ...cursor, pending: c.pending };
  } catch {
    return null;
  }
}

/**
 * What the Health Connect sync keeps on the phone: whether it is switched on, a cursor per record
 * type (Health Connect's changes token, when that type last synced and how far an unfinished
 * read has come), the last run's report, and the account all of it belongs to.
 * Each value is small and kept under its own key, in the keystore on Android.
 */
export class HealthConnectStorage implements CursorStore {
  constructor(private readonly backend: KeyValueBackend) {}

  async get(type: HcRecordType): Promise<Cursor | null> {
    try {
      return parseCursor(await this.backend.getItem(cursorKey(type)));
    } catch {
      return null;
    }
  }

  async set(type: HcRecordType, cursor: Cursor): Promise<void> {
    await this.backend.setItem(cursorKey(type), JSON.stringify(cursor));
  }

  /** Of these types, the ones whose first read (or a read after an expired token) is not done. */
  async unfinished(types: readonly HcRecordType[]): Promise<HcRecordType[]> {
    const left: HcRecordType[] = [];
    for (const type of SYNCED_TYPES) {
      if (!types.includes(type)) continue;
      const cursor = await this.get(type);
      if (!cursor?.token || cursor.pending) left.push(type);
    }
    return left;
  }

  async isEnabled(): Promise<boolean> {
    try {
      return (await this.backend.getItem(ENABLED_KEY)) === '1';
    } catch {
      return false;
    }
  }

  async setEnabled(on: boolean): Promise<void> {
    if (on) await this.backend.setItem(ENABLED_KEY, '1');
    else await this.backend.removeItem(ENABLED_KEY);
  }

  async lastReport(): Promise<SyncReport | null> {
    try {
      const raw = await this.backend.getItem(REPORT_KEY);
      return raw ? (JSON.parse(raw) as SyncReport) : null;
    } catch {
      return null;
    }
  }

  /** Kept small (secure storage prefers values under 2 KB): types with nothing to say are left out. */
  async saveReport(report: SyncReport): Promise<void> {
    const byType: SyncReport['byType'] = {};
    for (const [type, t] of Object.entries(report.byType)) {
      if (t && (t.sent || t.error || t.deletedSkipped)) {
        byType[type as HcRecordType] = t.error ? { ...t, error: t.error.slice(0, 160) } : t;
      }
    }
    const compact: SyncReport = { ...report, error: report.error?.slice(0, 300), byType };
    await this.backend.setItem(REPORT_KEY, JSON.stringify(compact));
  }

  /**
   * Tie what is kept to the account signed in. Another account's state is forgotten first, so
   * that person's phone data never goes to this account and this one starts with a backfill.
   * Returns whether the state kept is this account's (false when it started over).
   */
  async claim(account: string): Promise<boolean> {
    const owner = await this.backend.getItem(OWNER_KEY).catch(() => null);
    if (owner === account) return true;
    // Kept before the account was recorded (up to 0.2.x on Android): taken as this account's
    // while switched on, so an update does not read everything again.
    const kept = owner === null && (await this.isEnabled());
    if (!kept) await this.reset();
    await this.backend.setItem(OWNER_KEY, account);
    return kept;
  }

  /** Forget everything, so connecting again starts with a fresh backfill. */
  async reset(): Promise<void> {
    await this.backend.removeItem(OWNER_KEY);
    await this.backend.removeItem(ENABLED_KEY);
    await this.backend.removeItem(REPORT_KEY);
    for (const type of SYNCED_TYPES) await this.backend.removeItem(cursorKey(type));
  }
}
