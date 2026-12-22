/**
 * Times and words for the timeline. Times are epoch milliseconds of local wall time, as in
 * `window.ts`, so the UTC getters read the local clock.
 */
import { DAY_MS, dayLabel, type Tick } from '@/charts/scale';

import type { Card, Resolution, Win } from './window';

const HOUR_MS = 36e5;

/** A server time ("2026-12-21T13:40", or a date) as local wall-time milliseconds. */
export function parseLocal(s: string): number {
  return Date.parse(s.length <= 10 ? `${s.slice(0, 10)}T00:00Z` : `${s.slice(0, 16)}Z`);
}

/** "7:40 am". */
export function clock(ms: number): string {
  const d = new Date(ms);
  const h = d.getUTCHours();
  const m = String(d.getUTCMinutes()).padStart(2, '0');
  return `${h % 12 || 12}:${m} ${h < 12 ? 'am' : 'pm'}`;
}

/** "Today 7:40 am", "Yesterday 11:10 pm" or "Dec 18 7:40 am". */
export function when(ms: number, now: number): string {
  const days = Math.floor(now / DAY_MS) - Math.floor(ms / DAY_MS);
  const day = days === 0 ? 'Today' : days === 1 ? 'Yesterday' : dayLabel(ms, false);
  return `${day} ${clock(ms)}`;
}

/** "Today 7:40 am to now, every reading." */
export function caption(win: Win, now: number, card: Card, resolution: Resolution): string {
  const sameDay = Math.floor(win.start / DAY_MS) === Math.floor(win.end / DAY_MS);
  const end = win.end >= now - 60_000 ? 'now' : sameDay ? clock(win.end) : when(win.end, now);
  const what =
    card === 'sleep'
      ? 'one bar per night'
      : card === 'activity'
        ? resolution === 'raw'
          ? 'steps each hour'
          : 'steps each day'
        : resolution === 'raw'
          ? 'every reading'
          : 'hourly averages';
  return `${when(win.start, now)} to ${end}, ${what}.`;
}

const STEPS = [1, 2, 3, 6, 12, 24, 48, 168].map((h) => h * HOUR_MS);

/** Time ticks on whole hours or days, at most one per `room` px. Midnight is named by its date. */
export function timeTicks(lo: number, hi: number, width: number, room = 70): Tick[] {
  const most = Math.max(2, Math.floor(width / room));
  const step = STEPS.find((s) => (hi - lo) / s <= most) ?? 7 * DAY_MS;
  const ticks: Tick[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) {
    const d = new Date(t);
    const h = d.getUTCHours();
    const label =
      step >= DAY_MS || h === 0 ? dayLabel(t, false) : `${h % 12 || 12} ${h < 12 ? 'am' : 'pm'}`;
    ticks.push({ t, label });
  }
  return ticks;
}

/** "7 h 24 m" or "7 h 4 m", as the server writes it. */
export function hoursText(hours: number): string {
  const total = Math.round(hours * 60);
  return `${Math.floor(total / 60)} h ${total % 60} m`;
}
