import type { KeyValueBackend } from '@/auth/tokenStore';

import { SYNCED_TYPES, type Cursor, type CursorStore, type SyncReport } from './engine';
import type { HcRecordType } from './catalog';

const PREFIX = 'healthsync.hc';
const ENABLED_KEY = `${PREFIX}.enabled`;
const REPORT_KEY = `${PREFIX}.lastReport`;
const cursorKey = (type: HcRecordType) => `${PREFIX}.cursor.${type}`;

function parseCursor(raw: string | null): Cursor | null {
  if (!raw) return null;
  try {
    const c = JSON.parse(raw) as Partial<Cursor>;
    return {
      token: typeof c.token === 'string' && c.token ? c.token : null,
      syncedAt: typeof c.syncedAt === 'number' ? c.syncedAt : 0,
    };
  } catch {
    return null;
  }
}

/**
 * What the Health Connect sync keeps on the phone: whether it is switched on, a cursor per record
 * type (Health Connect's changes token and when that type last synced), and the last run's report.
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

  /** Forget everything, so connecting again starts with a fresh backfill. */
  async reset(): Promise<void> {
    await this.backend.removeItem(ENABLED_KEY);
    await this.backend.removeItem(REPORT_KEY);
    for (const type of SYNCED_TYPES) await this.backend.removeItem(cursorKey(type));
  }
}
