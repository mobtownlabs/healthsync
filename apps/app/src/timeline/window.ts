/**
 * Window logic for the zoomable timeline. All times are epoch milliseconds of local wall time, the
 * way `parseDay` treats server times (a naive local clock read as if it were UTC).
 */
import { DAY_MS } from '@/charts/scale';

export type Range = '6h' | '24h' | '3d' | '7d' | '30d';
export type Win = { start: number; end: number };
export type Resolution = 'raw' | 'hour';

const HOUR_MS = 36e5;

export const RANGE_MS: Record<Range, number> = {
  '6h': 6 * HOUR_MS,
  '24h': 24 * HOUR_MS,
  '3d': 3 * DAY_MS,
  '7d': 7 * DAY_MS,
  '30d': 30 * DAY_MS,
};

const MIN_WIDTH = HOUR_MS;
const MAX_WIDTH = 31 * DAY_MS;
/** The server answers raw readings up to exactly this width, hourly summaries beyond it. */
const RAW_MAX = 3 * DAY_MS;
/** The server rejects a span that touches more than this many local calendar days. */
const MAX_DAYS_TOUCHED = 31;

export function rangeWindow(range: Range, now: number): Win {
  return { start: now - RANGE_MS[range], end: now };
}

/** Width between 1 hour and 31 days, the end never past now (shifted back, keeping the width). */
export function clampWindow(w: Win, now: number): Win {
  const width = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, w.end - w.start));
  const end = Math.min(w.end, now);
  return { start: end - width, end };
}

/** Scale the width by `factor` (below 1 zooms in), keeping `focus` at the same place on screen. */
export function zoomWindow(w: Win, factor: number, focus: number, now: number): Win {
  const width = w.end - w.start;
  const at = width > 0 ? (focus - w.start) / width : 0.5;
  const next = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, width * factor));
  const start = focus - at * next;
  return clampWindow({ start, end: start + next }, now);
}

export function panWindow(w: Win, deltaMs: number, now: number): Win {
  return clampWindow({ start: w.start + deltaMs, end: w.end + deltaMs }, now);
}

/** The earliest start that keeps a span ending at `end` within 31 local calendar days. */
function earliestStart(end: number): number {
  return (Math.floor(end / DAY_MS) - (MAX_DAYS_TOUCHED - 1)) * DAY_MS;
}

const ORDER: Range[] = ['6h', '24h', '3d', '7d', '30d'];

/**
 * The span of the overview strip under the chart: the next range wider than the view (24 hours for
 * 6, 3 days for 24 hours, 7 for 3, 30 for 7), with the view in the middle, shifted so it never passes
 * now. A view of 30 days or more gets a strip of its own width, the widest the server answers.
 */
export function overviewWindow(w: Win, now: number): Win {
  const width = w.end - w.start;
  const next = ORDER.find((r) => RANGE_MS[r] > width);
  const span = next ? RANGE_MS[next] : width;
  const end = Math.min(now, w.end + (span - width) / 2);
  return { start: Math.max(end - span, earliestStart(end)), end };
}

/**
 * What to ask the server for: the visible window plus one width each side, never past now and never
 * over 31 calendar days, widened to cover the overview strip when that keeps the answer's resolution.
 * A raw view stays within 3 days, so the answer stays raw.
 */
export function fetchWindow(w: Win, now: number): Win {
  const width = w.end - w.start;
  const margin = width <= RAW_MAX ? Math.min(width, (RAW_MAX - width) / 2) : width;
  const end = Math.min(w.end + margin, now);
  const near = { start: Math.max(w.start - margin, earliestStart(end)), end };
  const strip = overviewWindow(w, now);
  const both = { start: Math.min(near.start, strip.start), end: Math.max(near.end, strip.end) };
  if (resolutionFor(both) !== resolutionFor(w)) return near;
  if (Math.floor(both.end / DAY_MS) - Math.floor(both.start / DAY_MS) + 1 > MAX_DAYS_TOUCHED)
    return near;
  return both;
}

/** True when `outer` holds all of `inner`. */
export function covers(outer: Win, inner: Win): boolean {
  return outer.start <= inner.start && outer.end >= inner.end;
}

export function resolutionFor(w: Win): Resolution {
  return w.end - w.start <= RAW_MAX ? 'raw' : 'hour';
}

/** True when the visible window leaves what is loaded, or needs the other resolution. */
export function needsFetch(
  visible: Win,
  loaded: Win | null,
  loadedResolution: Resolution | null,
): boolean {
  if (!loaded || !loadedResolution) return true;
  if (resolutionFor(visible) !== loadedResolution) return true;
  // The server cannot answer for more than 31 calendar days, so do not ask for what it would refuse.
  const start = Math.max(visible.start, earliestStart(visible.end));
  return start < loaded.start || visible.end > loaded.end;
}

export type Card = 'glucose' | 'sleep' | 'activity' | 'meals';

/** The range a card's timeline opens on, from the Home window it was opened from. */
export function startRange(card: Card, window: 'today' | '3d' | '7d'): Range {
  if (card === 'sleep') return '7d';
  return window === 'today' ? '24h' : window;
}

/** A local ISO minute for the query string, like "2026-12-21T13:40". */
export function toLocalIso(ms: number): string {
  return new Date(ms).toISOString().slice(0, 16);
}

/**
 * How far the server's local clock is from the device's, from Home's `as_of` ("2026-12-21T10:40")
 * and the device's local time then. When travelling, the phone's zone and the profile's differ.
 * 0 when Home sent no time.
 */
export function zoneGap(asOf: string | undefined, deviceNow: number): number {
  const at = asOf ? Date.parse(`${asOf.slice(0, 16)}Z`) : NaN;
  return Number.isNaN(at) ? 0 : at - deviceNow;
}

/** The device's local wall time to the minute, as epoch milliseconds read as UTC. */
export function nowLocal(): number {
  const local = Date.now() - new Date().getTimezoneOffset() * 60_000;
  return Math.floor(local / 60_000) * 60_000;
}
