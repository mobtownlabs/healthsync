import { parseDay, DAY_MS } from '@/charts/scale';
import { hoursText } from '@/timeline/format';
import {
  RANGE_MS,
  clampWindow,
  fetchWindow,
  needsFetch,
  overviewWindow,
  panWindow,
  rangeWindow,
  startRange,
  toLocalIso,
  zoomWindow,
} from '@/timeline/window';

const HOUR = 36e5;
const NOW = Date.UTC(2026, 11, 21, 13, 40);

describe('hours text', () => {
  it('writes minutes as the server does, without a leading zero', () => {
    expect(hoursText(7 + 4 / 60)).toBe('7 h 4 m');
    expect(hoursText(6.5)).toBe('6 h 30 m');
  });
});

describe('timeline window', () => {
  it('writes local ISO minutes that round trip with parseDay', () => {
    expect(toLocalIso(NOW)).toBe('2026-12-21T13:40');
    expect(toLocalIso(Date.UTC(2026, 0, 5, 3, 7))).toBe('2026-01-05T03:07');
    expect(parseDay(toLocalIso(NOW))).toBe(Date.UTC(2026, 11, 21));
  });

  it('builds a range window that ends at now', () => {
    expect(rangeWindow('6h', NOW)).toEqual({ start: NOW - 6 * HOUR, end: NOW });
    expect(rangeWindow('30d', NOW).start).toBe(NOW - 30 * DAY_MS);
    expect(RANGE_MS['3d']).toBe(3 * DAY_MS);
  });

  it('clamps the window to now and 31 days', () => {
    const w = rangeWindow('24h', NOW);
    // A pan past now shifts back to end at now, keeping the width.
    expect(panWindow(w, 5 * HOUR, NOW)).toEqual(w);
    expect(panWindow(w, -5 * HOUR, NOW)).toEqual({
      start: w.start - 5 * HOUR,
      end: NOW - 5 * HOUR,
    });
    // Zoom out past 31 days stops at 31 days.
    const out = zoomWindow(rangeWindow('30d', NOW), 10, NOW, NOW);
    expect(out.end - out.start).toBe(31 * DAY_MS);
    expect(out.end).toBe(NOW);
    // Zoom in stops at 1 hour.
    const inn = zoomWindow(w, 0.0001, NOW - HOUR, NOW);
    expect(inn.end - inn.start).toBe(HOUR);
    // A window in the future is pulled back, a tiny one is widened.
    expect(clampWindow({ start: NOW + HOUR, end: NOW + 3 * HOUR }, NOW)).toEqual({
      start: NOW - 2 * HOUR,
      end: NOW,
    });
    expect(clampWindow({ start: NOW - 60, end: NOW }, NOW).end - NOW + HOUR).toBe(HOUR);
  });

  it('zooms around the focus point', () => {
    const w = { start: NOW - 24 * HOUR, end: NOW - 12 * HOUR };
    const focus = w.start + 3 * HOUR;
    const z = zoomWindow(w, 0.5, focus, NOW);
    expect(z.end - z.start).toBe(6 * HOUR);
    expect((focus - z.start) / (z.end - z.start)).toBeCloseTo(0.25);
  });

  it('fetches one width each side, within now and 31 calendar days', () => {
    const vis = { start: NOW - 30 * HOUR, end: NOW - 20 * HOUR };
    expect(fetchWindow(vis, NOW)).toEqual({
      start: vis.start - 10 * HOUR,
      end: vis.end + 10 * HOUR,
    });
    // Near now the end is clamped, and raw stays raw (at most 3 days).
    const live = fetchWindow(rangeWindow('24h', NOW), NOW);
    expect(live.end).toBe(NOW);
    expect(live.end - live.start).toBeLessThanOrEqual(3 * DAY_MS);
    expect(live.start).toBeLessThanOrEqual(NOW - 24 * HOUR);
    // A wide window never touches more than 31 calendar days.
    const wide = fetchWindow(rangeWindow('30d', NOW), NOW);
    expect(wide.end).toBe(NOW);
    expect(Math.floor(wide.end / DAY_MS) - Math.floor(wide.start / DAY_MS) + 1).toBeLessThanOrEqual(
      31,
    );
    const full = fetchWindow({ start: NOW - 31 * DAY_MS, end: NOW }, NOW);
    expect(Math.floor(full.end / DAY_MS) - Math.floor(full.start / DAY_MS) + 1).toBeLessThanOrEqual(
      31,
    );
  });

  it('asks again when leaving the loaded span', () => {
    const loaded = { start: NOW - 3 * DAY_MS, end: NOW };
    const vis = rangeWindow('24h', NOW);
    expect(needsFetch(vis, null, null)).toBe(true);
    expect(needsFetch(vis, loaded, 'raw')).toBe(false);
    expect(
      needsFetch({ start: vis.start - 3 * DAY_MS, end: vis.end - 3 * DAY_MS }, loaded, 'raw'),
    ).toBe(true);
  });

  it('asks again when crossing the 3-day line', () => {
    const loaded = { start: NOW - 30 * DAY_MS, end: NOW };
    expect(needsFetch(rangeWindow('3d', NOW), loaded, 'raw')).toBe(false);
    expect(needsFetch(rangeWindow('3d', NOW), loaded, 'hour')).toBe(true);
    expect(needsFetch({ start: NOW - 3 * DAY_MS - 1, end: NOW }, loaded, 'raw')).toBe(true);
    expect(needsFetch({ start: NOW - 3 * DAY_MS - 1, end: NOW }, loaded, 'hour')).toBe(false);
  });

  it('picks the starting range for each card and window', () => {
    expect(startRange('glucose', 'today')).toBe('24h');
    expect(startRange('activity', '3d')).toBe('3d');
    expect(startRange('meals', '7d')).toBe('7d');
    expect(startRange('sleep', 'today')).toBe('7d');
    expect(startRange('sleep', '3d')).toBe('7d');
    expect(startRange('sleep', '7d')).toBe('7d');
  });

  it('gives the overview strip the next range up, so the box never fills it', () => {
    const span = (w: { start: number; end: number }) => w.end - w.start;
    expect(span(overviewWindow(rangeWindow('6h', NOW), NOW))).toBe(RANGE_MS['24h']);
    expect(span(overviewWindow(rangeWindow('24h', NOW), NOW))).toBe(RANGE_MS['3d']);
    expect(span(overviewWindow(rangeWindow('3d', NOW), NOW))).toBe(RANGE_MS['7d']);
    expect(span(overviewWindow(rangeWindow('7d', NOW), NOW))).toBe(RANGE_MS['30d']);
    // At now the strip ends at now, with the box at its right.
    expect(overviewWindow(rangeWindow('3d', NOW), NOW)).toEqual({
      start: NOW - 7 * DAY_MS,
      end: NOW,
    });
    // Moved back in time, the box sits in the middle and the strip never passes now.
    const back = { start: NOW - 10 * DAY_MS, end: NOW - 7 * DAY_MS };
    expect(overviewWindow(back, NOW)).toEqual({ start: NOW - 12 * DAY_MS, end: NOW - 5 * DAY_MS });
    const near = { start: NOW - 4 * DAY_MS, end: NOW - DAY_MS };
    expect(overviewWindow(near, NOW)).toEqual({ start: NOW - 7 * DAY_MS, end: NOW });
    // A view of 30 days or more is the widest the server answers, so the strip matches it.
    const wide = overviewWindow(rangeWindow('30d', NOW), NOW);
    expect(wide.end).toBe(NOW);
    expect(wide.start).toBeLessThanOrEqual(NOW - 30 * DAY_MS);
    expect(Math.floor(wide.end / DAY_MS) - Math.floor(wide.start / DAY_MS) + 1).toBeLessThanOrEqual(
      31,
    );
  });
});
