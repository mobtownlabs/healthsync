/** Number and date formatting and axis ticks, ported from the website's charts.js. */

export const DAY_MS = 864e5;

export function fmt(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '';
  return Math.abs(v) >= 100 ? String(Math.round(v)) : String(Math.round(v * 10) / 10);
}

export function fmtTick(v: number): string {
  return String(Math.round(v * 100) / 100);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** An ISO date (or date-time) as UTC midnight of that day, in ms. */
export function parseDay(s: string): number {
  const [y = 1970, m = 1, d = 1] = s.slice(0, 10).split('-').map(Number);
  return Date.UTC(y, m - 1, d);
}

export function dayLabel(t: number, withYear: boolean): string {
  const d = new Date(t);
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}${withYear ? `, ${d.getUTCFullYear()}` : ''}`;
}

/**
 * A weekly point sits at the week's first day. Name the whole week, and say when it is still under
 * way. `now` is for tests.
 */
export function weekLabel(t: number, now: Date = new Date()): string {
  const end = t + 6 * DAY_MS;
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return `Week of ${dayLabel(t, false)} to ${dayLabel(end, true)}${end >= today ? ' (so far)' : ''}`;
}

/** "Nice" ticks for a numeric range. */
export function niceTicks(lo: number, hi: number, count: number) {
  if (lo === hi) {
    lo -= 1;
    hi += 1;
  }
  const raw = (hi - lo) / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const nlo = Math.floor(lo / step) * step;
  const nhi = Math.ceil(hi / step) * step;
  const ticks: number[] = [];
  for (let v = nlo; v <= nhi + step / 1e6; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return { ticks, lo: nlo, hi: nhi };
}

export type Tick = { t: number; label: string };

/** Date ticks: years, months or weeks, at most one per 70 px, or per `room` for larger text. */
export function dateTicks(lo: number, hi: number, width: number, room = 70): Tick[] {
  const days = (hi - lo) / DAY_MS;
  const maxTicks = Math.max(2, Math.floor(width / room));
  const ticks: Tick[] = [];
  const first = new Date(lo);
  if (days > 3 * 365) {
    const years = Math.ceil(days / 365);
    const step = Math.max(1, Math.ceil(years / maxTicks));
    for (let y = first.getUTCFullYear() + 1; ; y += step) {
      const t = Date.UTC(y, 0, 1);
      if (t > hi) break;
      ticks.push({ t, label: String(y) });
    }
  } else if (days > 120) {
    const months = days / 30.4;
    const step = [1, 2, 3, 6, 12].find((m) => months / m <= maxTicks) ?? 12;
    let y = first.getUTCFullYear();
    let m = Math.ceil((first.getUTCMonth() + 1) / step) * step;
    for (;;) {
      if (m > 11) {
        y += Math.floor(m / 12);
        m %= 12;
      }
      const t = Date.UTC(y, m, 1);
      if (t > hi) break;
      ticks.push({
        t,
        label: m === 0 ? String(y) : MONTHS[m] + (step >= 3 || ticks.length === 0 ? ` ${y}` : ''),
      });
      m += step;
    }
  } else {
    const step = Math.max(1, Math.ceil(days / maxTicks / 7)) * 7;
    for (let t = lo; t <= hi; t += step * DAY_MS) ticks.push({ t, label: dayLabel(t, false) });
  }
  return ticks;
}

/** The first and the last date, as months when they are far apart. */
export function endTicks(lo: number, hi: number): Tick[] {
  const label = (t: number) => {
    const d = new Date(t);
    return hi - lo > 120 * DAY_MS
      ? `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`
      : dayLabel(t, false);
  };
  return [lo, hi].map((t) => ({ t, label: label(t) }));
}

/** Widths of letters as a share of the type size, about right for Helvetica, Roboto and San Francisco. */
function letterWidth(c: string): number {
  if ("iljI.,:;'|!".includes(c)) return 0.28;
  if ('ftr()[]-/ '.includes(c)) return 0.35;
  if ('mwMW%…'.includes(c)) return 0.88;
  if ('ckosvxyz'.includes(c)) return 0.52;
  return c >= 'A' && c <= 'Z' ? 0.7 : 0.56;
}

/** Rough width of a label in px, for layout before the text is drawn. A little over, not under. */
export function textWidth(text: string, fontSize: number, bold = false): number {
  let em = 0;
  for (const c of text) em += letterWidth(c);
  return em * fontSize * (bold ? 1.08 : 1);
}

/** Every tick, or every second, third and so on, so that no label touches the next. */
export function thinTicks(ticks: Tick[], sx: (t: number) => number, fontSize: number): Tick[] {
  const half = (t: Tick) => textWidth(t.label, fontSize) / 2;
  for (let step = 1; ; step++) {
    const kept = ticks.filter((_, i) => i % step === 0);
    if (
      kept.every((t, i) => !i || sx(t.t) - half(t) >= sx(kept[i - 1]!.t) + half(kept[i - 1]!) + 6)
    )
      return kept;
  }
}

/** From the middle of a line of text down to its baseline. */
export function toBaseline(fontSize: number): number {
  return fontSize * 0.32;
}

/** Cut a label to fit `px`, with an ellipsis. At least a few letters stay. */
export function fitText(text: string, px: number, fontSize: number, bold = false): string {
  if (textWidth(text, fontSize, bold) <= px) return text;
  let end = text.length - 1;
  while (end > 4 && textWidth(`${text.slice(0, end)}…`, fontSize, bold) > px) end--;
  return `${text.slice(0, end).trimEnd()}…`;
}

/** Spread labels at the given y positions so none is closer than `gap`, keeping their order. */
export function spreadLabels(ys: number[], gap: number, lo: number, hi: number): number[] {
  const order = ys.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y);
  const out = new Array<number>(ys.length);
  let prev = -Infinity;
  for (const o of order) {
    const y = Math.max(o.y, prev + gap);
    out[o.i] = y;
    prev = y;
  }
  // Pushed past the bottom: shift the stack back up.
  const over = Math.max(...out) - hi;
  if (over > 0) {
    for (let k = order.length - 1, limit = hi; k >= 0; k--) {
      const i = order[k]!.i;
      out[i] = Math.min(out[i]!, limit);
      limit = out[i]! - gap;
    }
  }
  return out.map((y) => Math.max(y, lo));
}
