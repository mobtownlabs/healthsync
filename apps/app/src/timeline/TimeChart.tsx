import { useMemo, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { GestureDetector } from 'react-native-gesture-handler';
import Svg, { Circle, G, Line, Polygon, Polyline, Rect, Text as SvgText } from 'react-native-svg';

import type { Timeline, TimelinePoint, TimelineSteps } from '@/api/types';
import { Legend, type LegendItem } from '@/charts/Legend';
import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from '@/charts/palette';
import { Plot, type Pointer, type Tip } from '@/charts/Plot';
import { DAY_MS, dayLabel, fitText, textWidth, thinTicks, toBaseline } from '@/charts/scale';
import { AppText } from '@/components/ui';
import { space } from '@/theme';

import { clock, parseLocal, timeTicks } from './format';
import { useTimeGestures } from './useTimeGestures';
import type { Win } from './window';

export type Layer = 'glucose' | 'steps' | 'heart_rate' | 'meals' | 'workouts' | 'sleep';

const HOUR_MS = 36e5;
const PAD_RIGHT = 12;
const PAD_TOP = 8;
const GLUCOSE_TICKS = [70, 140, 180, 250, 300, 350, 400];
const IN_RANGE = { lo: 70, hi: 140 };

/** The left and right padding every panel shares, so their time axes line up. */
export function chartFrame(width: number, size: number) {
  // Room for the widest y label, "250" on glucose or "12.5k" on steps.
  const left = Math.ceil(textWidth('12.5k', size) + 10);
  return { left, right: PAD_RIGHT, plotW: Math.max(width - left - PAD_RIGHT, 10) };
}

type Frame = ReturnType<typeof chartFrame> & { win: Win; size: number };

const sxFor = (f: Frame) => (t: number) =>
  f.left + ((t - f.win.start) / (f.win.end - f.win.start)) * f.plotW;

/** Panel heights grow half as fast as the text, as the other charts do. */
const scaled = (base: number, size: number) => Math.round(base * (1 + (size / TEXT_SIZE - 1) / 2));

/** "1,200" and, for axis labels, "1.2k". */
export const grouped = (n: number) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const compact = (n: number) => (n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n));

type Pt = { t: number; v: number; lo: number | null; hi: number | null };

const points = (rows: TimelinePoint[]): Pt[] =>
  rows.map((r) => ({ t: parseLocal(r.t), v: r.v, lo: r.lo, hi: r.hi }));

/** Points in the window plus one either side, so lines run to the edges. */
function visible(pts: Pt[], win: Win): Pt[] {
  const first = pts.findIndex((p) => p.t >= win.start);
  if (first < 0) return pts.length && pts[pts.length - 1]!.t < win.start ? [] : pts;
  let last = first;
  while (last < pts.length && pts[last]!.t <= win.end) last++;
  return pts.slice(Math.max(first - 1, 0), Math.min(last + 1, pts.length));
}

/** Runs of points without a gap longer than `gap`, so missing data shows as a break. */
function runs(pts: Pt[], gap: number): Pt[][] {
  const out: Pt[][] = [];
  for (const p of pts) {
    const run = out[out.length - 1];
    if (run && p.t - run[run.length - 1]!.t <= gap) run.push(p);
    else out.push([p]);
  }
  return out;
}

function nearest(pts: Pt[], t: number): Pt | null {
  let best: Pt | null = null;
  for (const p of pts) if (!best || Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
  return best;
}

/** The time of day, with the date when it is not the day of `now`. */
function stamp(t: number, now: number): string {
  return Math.floor(t / DAY_MS) === Math.floor(now / DAY_MS)
    ? clock(t)
    : `${dayLabel(t, false)}, ${clock(t)}`;
}

type Span = { start: number; end: number; label: string };
type Bands = { workouts: Span[]; sleep: Span[] };

/** Workouts and nights with both ends, as spans of time. */
export function spans(data: Timeline, layers: Layer[]): Bands {
  const workouts: Span[] = layers.includes('workouts')
    ? data.workouts.map((w) => {
        const start = parseLocal(w.start);
        return {
          start,
          end: w.end ? parseLocal(w.end) : start + 30 * 60_000,
          label: w.activity || 'Workout',
        };
      })
    : [];
  const sleep: Span[] = layers.includes('sleep')
    ? data.sleep.flatMap((n) =>
        n.start && n.end
          ? [{ start: parseLocal(n.start), end: parseLocal(n.end), label: 'Sleep' }]
          : [],
      )
    : [];
  return { workouts, sleep };
}

/** Shaded spans for workouts and sleep, clipped to the plot, named where the name fits. */
function SpanBands({
  f,
  top,
  bottom,
  items,
  color,
  opacity,
  prefix,
  labels,
  palette,
}: {
  f: Frame;
  top: number;
  bottom: number;
  items: Span[];
  color: string;
  opacity: number;
  prefix: string;
  labels: boolean;
  palette: ChartPalette;
}) {
  const sx = sxFor(f);
  return (
    <>
      {items.map((s, i) => {
        const x0 = Math.max(sx(s.start), f.left);
        const x1 = Math.min(sx(s.end), f.left + f.plotW);
        if (x1 <= x0) return null;
        const fits = labels && textWidth(s.label, f.size) + 8 <= x1 - x0;
        return (
          <G key={i} testID={`${prefix}-${i}`}>
            <Rect
              x={x0}
              y={top}
              width={x1 - x0}
              height={bottom - top}
              fill={color}
              fillOpacity={opacity}
            />
            {fits ? (
              <SvgText x={x0 + 4} y={top + f.size} fontSize={f.size} fill={palette.textSecondary}>
                {s.label}
              </SvgText>
            ) : null}
          </G>
        );
      })}
    </>
  );
}

function YGrid({
  f,
  ticks,
  sy,
  palette,
  format = String,
}: {
  f: Frame;
  ticks: number[];
  sy: (v: number) => number;
  palette: ChartPalette;
  format?: (v: number) => string;
}) {
  return (
    <>
      {ticks.map((t) => (
        <G key={t}>
          <Line
            x1={f.left}
            x2={f.left + f.plotW}
            y1={sy(t)}
            y2={sy(t)}
            stroke={palette.grid}
            strokeWidth={1}
          />
          <SvgText
            x={f.left - 6}
            y={sy(t) + toBaseline(f.size)}
            fontSize={f.size}
            fill={palette.textSecondary}
            textAnchor="end"
          >
            {format(t)}
          </SvgText>
        </G>
      ))}
    </>
  );
}

function XAxis({ f, y, palette }: { f: Frame; y: number; palette: ChartPalette }) {
  const sx = sxFor(f);
  const ticks = thinTicks(
    timeTicks(f.win.start, f.win.end, f.plotW, 70 * (f.size / TEXT_SIZE)),
    sx,
    f.size,
  );
  return (
    <G testID="time-axis">
      {ticks.map((t) => (
        <SvgText
          key={t.t}
          x={sx(t.t)}
          y={y}
          fontSize={f.size}
          fill={palette.textSecondary}
          textAnchor="middle"
        >
          {t.label}
        </SvgText>
      ))}
    </G>
  );
}

/** A line with breaks at gaps, and the hourly lowest to highest shaded behind it. */
function TraceLine({
  pts,
  gap,
  sx,
  sy,
  color,
  band,
}: {
  pts: Pt[];
  gap: number;
  sx: (t: number) => number;
  sy: (v: number) => number;
  color: string;
  band: string;
}) {
  return (
    <>
      {runs(pts, gap).map((run, i) => {
        const ranged = run.filter((p) => p.lo !== null && p.hi !== null);
        return (
          <G key={i}>
            {ranged.length > 1 ? (
              <Polygon
                points={
                  ranged.map((p) => `${sx(p.t)},${sy(p.hi!)}`).join(' ') +
                  ' ' +
                  ranged
                    .slice()
                    .reverse()
                    .map((p) => `${sx(p.t)},${sy(p.lo!)}`)
                    .join(' ')
                }
                fill={band}
              />
            ) : null}
            {run.length > 1 ? (
              <Polyline
                points={run.map((p) => `${sx(p.t)},${sy(p.v)}`).join(' ')}
                fill="none"
                stroke={color}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            ) : (
              <Circle cx={sx(run[0]!.t)} cy={sy(run[0]!.v)} r={2.5} fill={color} />
            )}
          </G>
        );
      })}
    </>
  );
}

function Crosshair({
  x,
  y,
  top,
  bottom,
  color,
  palette,
}: {
  x: number;
  y: number | null;
  top: number;
  bottom: number;
  color: string;
  palette: ChartPalette;
}) {
  return (
    <G>
      <Line x1={x} x2={x} y1={top} y2={bottom} stroke={palette.textSecondary} strokeWidth={1} />
      {y !== null ? (
        <Circle cx={x} cy={y} r={5} fill={color} stroke={palette.surface} strokeWidth={2} />
      ) : null}
    </G>
  );
}

const timeAtX = (f: Frame, x: number) =>
  f.win.start + ((x - f.left) / f.plotW) * (f.win.end - f.win.start);

/** The glucose panel: the line, the 70 to 140 band, workouts and sleep shaded, meals marked. */
function GlucosePanel({
  f,
  data,
  layers,
  now,
  selectedMeal,
  onSelectMeal,
  bands,
  panning,
}: {
  f: Frame;
  data: Timeline;
  layers: Layer[];
  now: number;
  selectedMeal: number | null;
  onSelectMeal: (id: number) => void;
  bands: Bands;
  panning: boolean;
}) {
  const palette = useChartPalette();
  const [held, setPointer] = useState<Pointer | null>(null);
  const pointer = panning ? null : held;
  const all = useMemo(() => points(data.glucose), [data.glucose]);
  const pts = useMemo(() => visible(all, f.win), [all, f.win]);
  const { workouts, sleep } = bands;
  const meals = useMemo(
    () =>
      layers.includes('meals')
        ? data.meals
            .map((m) => ({ ...m, ms: parseLocal(m.t) }))
            .filter((m) => m.ms >= f.win.start && m.ms <= f.win.end)
        : [],
    [data.meals, layers, f.win],
  );
  const hourly = data.resolution === 'hour';

  const H = scaled(220, f.size);
  const bottom = H - f.size - 12;
  const values = pts.flatMap((p) => [p.v, p.hi ?? p.v, p.lo ?? p.v]);
  const lo = Math.min(40, ...values);
  const hi = Math.max(250, ...values);
  const sx = sxFor(f);
  const sy = (v: number) => PAD_TOP + (1 - (v - lo) / (hi - lo)) * (bottom - PAD_TOP);
  const ticks = GLUCOSE_TICKS.filter((t) => t >= lo && t <= hi);
  const zone = palette.zones.good!;

  let tip: Tip | null = null;
  let overlay: ReactNode = null;
  const at = pointer ? nearest(pts, timeAtX(f, pointer.x)) : null;
  if (pointer && at) {
    const meal = data.meals
      .map((m) => parseLocal(m.t))
      .filter((t) => t <= at.t && at.t - t <= 3 * HOUR_MS)
      .pop();
    const after =
      meal !== undefined ? `, ${Math.round((at.t - meal) / 60_000)} min after a meal` : '';
    const during = workouts.find((w) => at.t >= w.start && at.t <= w.end);
    tip = {
      x: sx(at.t),
      y: pointer.y,
      lines: hourly
        ? [
            `${Math.round(at.v)} mg/dL average`,
            `${stamp(at.t, now)} to ${clock(at.t + HOUR_MS)}`,
            at.lo !== null && at.hi !== null ? `Lowest ${at.lo}, highest ${at.hi}` : '',
          ]
        : [`${Math.round(at.v)} mg/dL`, `${stamp(at.t, now)}${after}`, during ? during.label : ''],
    };
    overlay = (
      <Crosshair
        x={sx(at.t)}
        y={sy(at.v)}
        top={PAD_TOP}
        bottom={bottom}
        color={palette.series}
        palette={palette}
      />
    );
  }

  // Meal names beside their markers, only where the next marker leaves room.
  const mealXs = meals.map((m) => sx(m.ms));
  const mealLabel = (m: (typeof meals)[number], i: number) => {
    const room = (i + 1 < mealXs.length ? mealXs[i + 1]! : f.left + f.plotW) - mealXs[i]! - 14;
    if (!m.description || room < textWidth('Lunch', f.size)) return null;
    return fitText(m.description, Math.min(room, 140), f.size);
  };

  return (
    <View>
      <Plot
        width={f.left + f.plotW + f.right}
        height={H}
        label={`Glucose, ${pts.length} readings shown, with meals, workouts and sleep`}
        tip={tip}
        onPointer={setPointer}
        overlay={overlay}
        testID="timeline-glucose"
      >
        <Rect
          x={f.left}
          y={sy(IN_RANGE.hi)}
          width={f.plotW}
          height={sy(IN_RANGE.lo) - sy(IN_RANGE.hi)}
          fill={zone.color}
          fillOpacity={zone.opacity}
        />
        <SpanBands
          f={f}
          top={PAD_TOP}
          bottom={bottom}
          items={sleep}
          color={palette.sleep}
          opacity={palette.layers.sleep}
          prefix="sleep-band"
          labels
          palette={palette}
        />
        <SpanBands
          f={f}
          top={PAD_TOP}
          bottom={bottom}
          items={workouts}
          color={palette.workout}
          opacity={palette.layers.workout}
          prefix="workout-band"
          labels
          palette={palette}
        />
        <YGrid f={f} ticks={ticks} sy={sy} palette={palette} />
        <SvgText
          x={f.left + f.plotW - 4}
          y={sy(IN_RANGE.lo) - 4}
          fontSize={f.size}
          fill={palette.textSecondary}
          textAnchor="end"
        >
          70 to 140
        </SvgText>
        <TraceLine
          pts={pts}
          gap={hourly ? 2 * HOUR_MS : 20 * 60_000}
          sx={sx}
          sy={sy}
          color={palette.series}
          band={palette.band}
        />
        {meals.map((m, i) => {
          const x = sx(m.ms);
          const label = mealLabel(m, i);
          const chosen = m.id === selectedMeal;
          return (
            <G key={m.id}>
              <Line
                x1={x}
                x2={x}
                y1={PAD_TOP}
                y2={bottom}
                stroke={palette.meal}
                strokeWidth={chosen ? 2 : 1}
                strokeDasharray="3 3"
              />
              <Circle
                cx={x}
                cy={bottom}
                r={chosen ? 6 : 5}
                fill={palette.meal}
                stroke={palette.surface}
                strokeWidth={2}
              />
              {label ? (
                <SvgText x={x + 8} y={bottom - 6} fontSize={f.size} fill={palette.textSecondary}>
                  {label}
                </SvgText>
              ) : null}
            </G>
          );
        })}
        <XAxis f={f} y={H - 4} palette={palette} />
      </Plot>
      {pts.length ? null : (
        <EmptyNote f={f} top={PAD_TOP} bottom={bottom} text="No glucose readings in this period." />
      )}
      {meals.map((m) => (
        <Pressable
          key={m.id}
          testID={`meal-${m.id}`}
          accessibilityRole="button"
          accessibilityLabel={`Meal at ${clock(m.ms)}${m.description ? `, ${m.description}` : ''}`}
          accessibilityState={{ selected: m.id === selectedMeal }}
          onPress={() => onSelectMeal(m.id)}
          hitSlop={6}
          style={[styles.mealHit, { left: sx(m.ms) - 16, top: bottom - 16 }]}
        />
      ))}
    </View>
  );
}

/** Steps per hour or per day as bars, workouts shaded behind them. */
function StepsPanel({
  f,
  data,
  now,
  axis,
  bands,
  panning,
}: {
  f: Frame;
  data: Timeline;
  now: number;
  axis: boolean;
  bands: Bands;
  panning: boolean;
}) {
  const palette = useChartPalette();
  const [held, setPointer] = useState<Pointer | null>(null);
  const pointer = panning ? null : held;
  const bars = useMemo(
    () =>
      data.steps
        .map((s: TimelineSteps) => ({
          start: parseLocal(s.start),
          end: parseLocal(s.end),
          n: s.steps,
        }))
        .filter((b) => b.end > f.win.start && b.start < f.win.end),
    [data.steps, f.win],
  );
  const { workouts } = bands;
  const H = scaled(axis ? 150 : 90, f.size);
  const bottom = axis ? H - f.size - 12 : H - 4;
  const top = PAD_TOP + f.size / 2;
  const max = Math.max(1, ...bars.map((b) => b.n));
  const sx = sxFor(f);
  const sy = (v: number) => bottom - (v / max) * (bottom - top);
  const daily = data.resolution === 'hour';

  let tip: Tip | null = null;
  let overlay: ReactNode = null;
  if (pointer) {
    const t = timeAtX(f, pointer.x);
    const bar = bars.find((b) => t >= b.start && t < b.end);
    if (bar) {
      tip = {
        x: sx((bar.start + bar.end) / 2),
        y: pointer.y,
        lines: [
          `${grouped(bar.n)} steps`,
          daily ? dayLabel(bar.start, true) : `${stamp(bar.start, now)} to ${clock(bar.end)}`,
        ],
      };
      overlay = (
        <Rect
          x={Math.max(sx(bar.start), f.left) + 1}
          y={sy(bar.n)}
          width={Math.max(
            Math.min(sx(bar.end), f.left + f.plotW) - Math.max(sx(bar.start), f.left) - 2,
            1,
          )}
          height={bottom - sy(bar.n)}
          fill="none"
          stroke={palette.text}
          strokeWidth={1.5}
        />
      );
    }
  }
  return (
    <View>
      <Plot
        width={f.left + f.plotW + f.right}
        height={H}
        label={`Steps each ${daily ? 'day' : 'hour'}, ${bars.length} shown`}
        tip={tip}
        onPointer={setPointer}
        overlay={overlay}
        testID="timeline-steps"
      >
        <SpanBands
          f={f}
          top={top}
          bottom={bottom}
          items={workouts}
          color={palette.workout}
          opacity={palette.layers.workout}
          prefix="workout-steps"
          labels={axis}
          palette={palette}
        />
        <YGrid f={f} ticks={[max]} sy={sy} palette={palette} format={compact} />
        {bars.map((b) => {
          const x0 = Math.max(sx(b.start), f.left) + 1;
          const x1 = Math.min(sx(b.end), f.left + f.plotW) - 1;
          if (x1 <= x0 || b.n <= 0) return null;
          const h = bottom - sy(b.n);
          const r = Math.min(4, (x1 - x0) / 2, h);
          return (
            <G key={b.start}>
              <Rect x={x0} y={sy(b.n)} width={x1 - x0} height={h} rx={r} fill={palette.series} />
              {/* Square at the baseline: only the top corners are rounded. */}
              <Rect
                x={x0}
                y={bottom - Math.min(r, h)}
                width={x1 - x0}
                height={Math.min(r, h)}
                fill={palette.series}
              />
            </G>
          );
        })}
        <Line x1={f.left} x2={f.left + f.plotW} y1={bottom} y2={bottom} stroke={palette.grid} />
        {axis ? <XAxis f={f} y={H - 4} palette={palette} /> : null}
      </Plot>
      {bars.length || daily ? null : (
        <EmptyNote
          f={f}
          top={top}
          bottom={bottom}
          text="No hourly steps here. Garmin sends a daily total, choose 7 days."
        />
      )}
    </View>
  );
}

/** Says why a panel is empty, so a blank never reads as zero. Over the plot, never in the way of a touch. */
function EmptyNote({
  f,
  top,
  bottom,
  text,
}: {
  f: Frame;
  top: number;
  bottom: number;
  text: string;
}) {
  return (
    <View
      pointerEvents="none"
      style={[styles.empty, { left: f.left, width: f.plotW, top, height: bottom - top }]}
    >
      <AppText variant="small" tone="secondary" style={styles.emptyText}>
        {text}
      </AppText>
    </View>
  );
}

/** Heart rate from the phone, a line with its own axis. */
function HeartRatePanel({
  f,
  data,
  now,
  axis,
  bands,
  panning,
}: {
  f: Frame;
  data: Timeline;
  now: number;
  axis: boolean;
  bands: Bands;
  panning: boolean;
}) {
  const palette = useChartPalette();
  const [held, setPointer] = useState<Pointer | null>(null);
  const pointer = panning ? null : held;
  const all = useMemo(() => points(data.heart_rate), [data.heart_rate]);
  const pts = useMemo(() => visible(all, f.win), [all, f.win]);
  const H = scaled(axis ? 140 : 110, f.size);
  const bottom = axis ? H - f.size - 12 : H - 4;
  const values = pts.flatMap((p) => [p.v, p.hi ?? p.v, p.lo ?? p.v]);
  const lo = Math.floor((values.length ? Math.min(...values) : 50) / 10) * 10 - 10;
  const hi = Math.ceil((values.length ? Math.max(...values) : 120) / 10) * 10 + 10;
  const sx = sxFor(f);
  const sy = (v: number) => PAD_TOP + (1 - (v - lo) / (hi - lo)) * (bottom - PAD_TOP);
  const hourly = data.resolution === 'hour';
  let tip: Tip | null = null;
  let overlay: ReactNode = null;
  const at = pointer ? nearest(pts, timeAtX(f, pointer.x)) : null;
  if (pointer && at) {
    tip = {
      x: sx(at.t),
      y: pointer.y,
      lines: [
        `${Math.round(at.v)} bpm${hourly ? ' average' : ''}`,
        hourly ? `${stamp(at.t, now)} to ${clock(at.t + HOUR_MS)}` : stamp(at.t, now),
      ],
    };
    overlay = (
      <Crosshair
        x={sx(at.t)}
        y={sy(at.v)}
        top={PAD_TOP}
        bottom={bottom}
        color={palette.series}
        palette={palette}
      />
    );
  }
  return (
    <Plot
      width={f.left + f.plotW + f.right}
      height={H}
      label={`Heart rate, ${pts.length} readings shown`}
      tip={tip}
      onPointer={setPointer}
      overlay={overlay}
      testID="timeline-heart_rate"
    >
      <SpanBands
        f={f}
        top={PAD_TOP}
        bottom={bottom}
        items={bands.workouts}
        color={palette.workout}
        opacity={palette.layers.workout}
        prefix="workout-heart"
        labels={false}
        palette={palette}
      />
      <YGrid f={f} ticks={[lo + 10, hi - 10]} sy={sy} palette={palette} />
      <TraceLine
        pts={pts}
        gap={hourly ? 2 * HOUR_MS : 30 * 60_000}
        sx={sx}
        sy={sy}
        color={palette.series}
        band={palette.band}
      />
      {axis ? <XAxis f={f} y={H - 4} palette={palette} /> : null}
    </Plot>
  );
}

/** A wider period than the chart, small, with a box around the part the chart shows. */
function Overview({
  f,
  data,
  loaded,
  kind,
}: {
  f: Frame;
  data: Timeline;
  loaded: Win;
  kind: 'glucose' | 'steps';
}) {
  const palette = useChartPalette();
  const H = 44;
  const sx = sxFor({ ...f, win: loaded });
  const glucose = useMemo(() => points(data.glucose), [data.glucose]);
  const steps = data.steps.map((s) => ({
    start: parseLocal(s.start),
    end: parseLocal(s.end),
    n: s.steps,
  }));
  const values = kind === 'glucose' ? glucose.map((p) => p.v) : steps.map((s) => s.n);
  const lo = kind === 'glucose' ? Math.min(40, ...values) : 0;
  const hi = kind === 'glucose' ? Math.max(250, ...values) : Math.max(1, ...values);
  const sy = (v: number) => 4 + (1 - (v - lo) / (hi - lo)) * (H - 8);
  const x0 = Math.max(sx(f.win.start), f.left);
  const x1 = Math.min(sx(f.win.end), f.left + f.plotW);
  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel="A wider view, with a box around the part the chart shows"
      testID="timeline-overview"
    >
      <Svg width={f.left + f.plotW + f.right} height={H}>
        {kind === 'glucose' ? (
          <TraceLine
            pts={glucose}
            gap={data.resolution === 'hour' ? 2 * HOUR_MS : 20 * 60_000}
            sx={sx}
            sy={sy}
            color={palette.context}
            band="none"
          />
        ) : (
          steps.map((s) => (
            <Rect
              key={s.start}
              x={sx(s.start) + 0.5}
              y={sy(s.n)}
              width={Math.max(sx(s.end) - sx(s.start) - 1, 0.5)}
              height={H - 4 - sy(s.n)}
              fill={palette.context}
            />
          ))
        )}
        <Rect
          x={x0}
          y={1}
          width={Math.max(x1 - x0, 2)}
          height={H - 2}
          rx={3}
          fill={palette.band}
          stroke={palette.series}
          strokeWidth={1.5}
        />
      </Svg>
    </View>
  );
}

/** The layers' names for the legend, with the swatch each is drawn with. */
export function legendItems(layers: Layer[], palette: ChartPalette): LegendItem[] {
  const items: LegendItem[] = [];
  if (layers.includes('glucose')) items.push({ name: 'Glucose', color: palette.series });
  if (layers.includes('glucose') && layers.includes('meals'))
    items.push({ name: 'Meal', color: palette.meal, kind: 'dot' });
  if (layers.includes('workouts'))
    items.push({ name: 'Workout', color: palette.workout, kind: 'area', opacity: 0.45 });
  if (layers.includes('glucose') && layers.includes('sleep'))
    items.push({ name: 'Sleep', color: palette.sleep, kind: 'area', opacity: 0.35 });
  if (layers.includes('glucose')) {
    const zone = palette.zones.good!;
    items.push({ name: '70 to 140', color: zone.color, kind: 'area', opacity: zone.opacity * 3 });
  }
  if (!layers.includes('glucose') && layers.includes('steps'))
    items.push({ name: 'Steps', color: palette.series, kind: 'area', opacity: 1 });
  return items;
}

/**
 * The zoomable time chart. `data` is everything loaded; `win` is the part shown. Glucose leads when
 * it is a layer, with steps in a panel underneath; otherwise steps lead, with heart rate below when
 * the phone sent any. Every panel has its own y-axis on the same time axis.
 */
export function TimeChart({
  data,
  win,
  layers,
  onWindowChange,
  now,
  width,
  overview,
  selectedMeal = null,
  onSelectMeal = () => undefined,
}: {
  data: Timeline;
  win: Win;
  layers: Layer[];
  onWindowChange: (w: Win) => void;
  now: number;
  width: number;
  /** The overview strip's span and its data, a wider view than `win`. */
  overview: { win: Win; data: Timeline };
  selectedMeal?: number | null;
  onSelectMeal?: (id: number) => void;
}) {
  const palette = useChartPalette();
  const size = useChartTextSize();
  const f: Frame = useMemo(() => ({ ...chartFrame(width, size), win, size }), [width, win, size]);
  const { gesture, view, panning } = useTimeGestures(win, now, f.left, f.plotW, onWindowChange);
  const bands = useMemo(() => spans(data, layers), [data, layers]);
  const glucose = layers.includes('glucose');
  const heart = layers.includes('heart_rate') && data.heart_rate.length > 0;
  const daily = data.resolution === 'hour';
  return (
    <View style={styles.chart}>
      <GestureDetector gesture={gesture}>
        <View ref={view} style={styles.panels} collapsable={false}>
          {glucose ? (
            <GlucosePanel
              f={f}
              data={data}
              layers={layers}
              now={now}
              selectedMeal={selectedMeal}
              onSelectMeal={onSelectMeal}
              bands={bands}
              panning={panning}
            />
          ) : null}
          {layers.includes('steps') ? (
            <>
              <AppText variant="caption" tone="secondary">
                {daily ? 'Steps each day' : 'Steps each hour'}
              </AppText>
              <StepsPanel
                f={f}
                data={data}
                now={now}
                axis={!glucose && !heart}
                bands={bands}
                panning={panning}
              />
            </>
          ) : null}
          {heart ? (
            <>
              <AppText variant="caption" tone="secondary">
                Heart rate, bpm
              </AppText>
              <HeartRatePanel
                f={f}
                data={data}
                now={now}
                axis={!glucose}
                bands={bands}
                panning={panning}
              />
            </>
          ) : null}
        </View>
      </GestureDetector>
      <AppText variant="caption" tone="secondary">
        A wider view, the box is the part shown above
      </AppText>
      <Overview
        f={f}
        data={overview.data}
        loaded={overview.win}
        kind={glucose ? 'glucose' : 'steps'}
      />
      <Legend items={legendItems(layers, palette)} testID="timeline-legend" />
    </View>
  );
}

const styles = StyleSheet.create({
  chart: { gap: space.xs },
  panels: { gap: space.xs },
  mealHit: { position: 'absolute', width: 32, height: 32 },
  empty: {
    position: 'absolute',
    alignItems: 'center',
    justifyContent: 'center',
    padding: space.sm,
  },
  emptyText: { textAlign: 'center' },
});
