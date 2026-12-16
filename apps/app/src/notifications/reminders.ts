/**
 * Dose reminders: the server's reminder plan (GET /api/v1/doses/status) turned into local
 * notifications. Everything is rescheduled from the plan whenever the app opens, a dose is logged
 * or a schedule changes. Only the app's own dose notifications are cancelled, found by the
 * identifier prefix, so other notifications are left alone.
 */
import { unwrap, type ApiClient } from '@/api/client';
import type { DoseStatus } from '@/api/types';

import * as notifier from './notifier';
import type { PermissionState, ReminderRequest } from './notifier';

export const ID_PREFIX = 'dose-';
/** iOS keeps at most 64 scheduled notifications per app; leave room for others. */
export const MAX_SCHEDULED = 60;

/**
 * The notifications to schedule for a status answer: each reminder still ahead of `now`, soonest
 * first. The text comes from the server, which names the drug only when the schedule allows it.
 */
export function remindersFor(status: DoseStatus, now: Date = new Date()): ReminderRequest[] {
  const out: ReminderRequest[] = [];
  for (const s of status.schedules) {
    if (!s.active) continue;
    for (const r of s.reminders) {
      const at = Date.parse(r.at);
      if (Number.isNaN(at) || at <= now.getTime()) continue;
      out.push({
        identifier: `${ID_PREFIX}${s.id}-${r.kind}-${at}`,
        title: r.title,
        body: r.body,
        date: new Date(at),
        data: { kind: 'dose', url: '/doses' },
      });
    }
  }
  out.sort((a, b) => a.date.getTime() - b.date.getTime());
  return out.slice(0, MAX_SCHEDULED);
}

export type SyncResult = { permission: PermissionState; scheduled: number };

/** Cancel the app's dose notifications and schedule the plan again. */
export async function applyReminders(
  requests: ReminderRequest[],
  n: Pick<typeof notifier, 'scheduledIds' | 'cancel' | 'schedule' | 'ensureChannel'> = notifier,
): Promise<number> {
  for (const id of await n.scheduledIds()) {
    if (id.startsWith(ID_PREFIX)) await n.cancel(id);
  }
  if (!requests.length) return 0;
  await n.ensureChannel();
  for (const r of requests) await n.schedule(r);
  return requests.length;
}

let running: Promise<SyncResult> | null = null;

/**
 * Fetch the plan and reschedule. Does nothing without notification permission. One sync runs at a
 * time; a call while one runs waits for it and then runs again, so the latest change wins.
 */
export async function syncReminders(api: ApiClient, status?: DoseStatus): Promise<SyncResult> {
  const previous = running;
  const run = (async () => {
    if (previous) await previous.catch(() => undefined);
    const permission = await notifier.getPermission();
    if (permission !== 'granted') return { permission, scheduled: 0 };
    const plan = status ?? (await unwrap(api.GET('/api/v1/doses/status')));
    return { permission, scheduled: await applyReminders(remindersFor(plan)) };
  })();
  running = run;
  try {
    return await run;
  } finally {
    if (running === run) running = null;
  }
}
