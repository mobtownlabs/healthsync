import { memo, useMemo, useState } from 'react';
import { Circle, G, Line, Polygon, Polyline, Rect, Text as SvgText } from 'react-native-svg';

import { Legend } from './Legend';
import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import {
  DAY_MS,
  dateTicks,
  dayLabel,
  endTicks,
  fitText,
  fmt,
  fmtTick,
  niceTicks,
  parseDay,
  spreadLabels,
  textWidth,
  thinTicks,
  toBaseline,
  weekLabel,
  type Tick,
} from './scale';
import type { LineSpec, Zone } from './types';

const PAD = { top: 18, right: 64, bottom: 30, left: 44 };
const HEIGHT = 240;

type Pt = [number, number, unknown?];
type Box = { x0: number; x1: number; y0: number; y1: number };
/** A label placed in the plot: its left edge and baseline, and the room it takes. */
type Label = { text: string; x: number; y: number; box: Box };

const near = (b: Box, o: Box) => b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 + 4 && b.y1 + 4 > o.y0;

/**
 * Everything about a line chart that does not depend on the pointer, for text of `size` px.
 * Exported for tests.
 */
export function lineLayout(spec: LineSpec, width: number, size: number = TEXT_SIZE) {
  const isDate = spec.x.kind === 'date';
  const xv = (x: string | number) => (isDate ? parseDay(String(x)) : Number(x));
  const series = spec.series.map((s) => ({
    ...s,
    pts: s.points
      .filter((p) => p[1] !== null && p[1] !== undefined)
      .map((p) => [xv(p[0]), p[1] as number, p[2]] as Pt),
  }));
  const band = spec.band
    ? spec.band.points
        .filter((b) => b[1] !== null && b[2] !== null)
        .map((b) => [xv(b[0]), b[1] as number, b[2] as number] as [number, number, number])
    : null;
  const all = series.flatMap((s) => s.pts);
  if (!all.length) return null;
  let xlo = Math.min(...all.map((p) => p[0]));
  let xhi = Math.max(...all.map((p) => p[0]));
  if (xlo === xhi) {
    xlo -= isDate ? DAY_MS * 3 : 1;
    xhi += isDate ? DAY_MS * 3 : 1;
  }
  const zones = spec.zones ?? [];
  const refs = spec.refs ?? [];
  let ys = all
    .map((p) => p[1])
    .concat(band ? band.flatMap((b) => [b[1], b[2]]) : [])
    .concat(refs.map((r) => r.y));
  if (zones.length) {
    // Stretch the axis to the nearest zone boundary above and below the data, for context.
    const lo = Math.min(...ys);
    const hi = Math.max(...ys);
    const span = Math.max(hi - lo, Math.abs(hi) * 0.1, 1);
    const bounds = [
      ...new Set(
        zones.flatMap((z) => [z.min, z.max]).filter((b): b is number => typeof b === 'number'),
      ),
    ].sort((a, b) => a - b);
    const below = bounds.filter((b) => b <= lo && b >= lo - span * 1.5).pop();
    const above = bounds.find((b) => b >= hi && b <= hi + span * 1.5);
    ys = ys.concat([below, above].filter((b): b is number => b !== undefined));
  }
  const yMin = typeof spec.y.min === 'number' ? spec.y.min : null;
  const yMax = typeof spec.y.max === 'number' ? spec.y.max : null;
  let ylo = yMin ?? Math.min(...ys);
  let yhi = yMax ?? Math.max(...ys);
  const padY = (yhi - ylo) * 0.08 || 1;
  if (yMin === null) ylo -= padY;
  if (yMax === null) yhi += padY;
  const yt = niceTicks(ylo, yhi, 4);
  if (yMin === null) ylo = yt.lo;
  if (yMax === null) yhi = yt.hi;

  const W = width;
  const larger = size / TEXT_SIZE;
  const H = Math.round(HEIGHT * (1 + (larger - 1) / 2));
  const padTop = Math.max(PAD.top, size);
  const plotBottom = H - Math.max(PAD.bottom, size + 17);
  const drawn = series.filter((s) => s.pts.length);
  // Room on the right for the end-of-line labels, but never more than a third of the width. Where
  // the names do not fit the values stand alone, and the legend has the names.
  const endRoom = (names: boolean) =>
    Math.max(...drawn.map((s) => textWidth(endLabel(s, names), size, true) + 14));
  const endLabel = (s: (typeof series)[number], names: boolean) =>
    fmt(s.pts[s.pts.length - 1]![1]) + (names ? ` ${s.name.toLowerCase()}` : '');
  const maxRight = Math.max(PAD.right, W / 3);
  const named = series.length > 1 && endRoom(true) <= maxRight;
  const right = Math.max(PAD.right, endRoom(named));
  const yticks = yt.ticks.filter((t) => t >= ylo && t <= yhi);
  const left = Math.max(PAD.left, ...yticks.map((t) => textWidth(fmtTick(t), size) + 8));
  const plotW = Math.max(W - left - right, 10);
  const sx = (x: number) => left + ((x - xlo) / (xhi - xlo)) * plotW;
  const sy = (y: number) => padTop + (1 - (y - ylo) / (yhi - ylo)) * (plotBottom - padTop);

  let xticks: Tick[];
  if (isDate) xticks = dateTicks(xlo, xhi, plotW, 70 * larger);
  else
    xticks = (spec.x.ticks ?? []).map((t) => ({
      t,
      label: spec.x.labels?.[String(t)] ?? String(t),
    }));
  xticks = thinTicks(xticks, sx, size);
  if (isDate && xticks.length < 2) {
    // One date says nothing about the length of time, so name both ends instead.
    xticks = thinTicks(endTicks(xlo, xhi), sx, size);
  }

  const endYs = spreadLabels(
    drawn.map((s) => sy(s.pts[s.pts.length - 1]![1]) + toBaseline(size)),
    size + 2,
    padTop,
    plotBottom + 6,
  );
  const ends = drawn.map((s, i) => {
    const last = s.pts[s.pts.length - 1]!;
    return { name: s.name, x: sx(last[0]) + 7, y: endYs[i]!, text: endLabel(s, named) };
  });
  const xsAll = [...new Set(all.map((p) => p[0]))].sort((a, b) => a - b);

  // Zone and span labels go where they do not sit on the line or on each other.
  const marks: [number, number][] = [];
  for (const s of drawn) {
    s.pts.forEach((p, i) => {
      const next = s.pts[i + 1];
      marks.push([sx(p[0]), sy(p[1])]);
      if (next) {
        // Samples every few pixels along the segment, so a long one still counts.
        const n = Math.max(
          2,
          Math.ceil(Math.hypot(sx(next[0]) - sx(p[0]), sy(next[1]) - sy(p[1])) / 5),
        );
        for (let k = 1; k < n; k++) {
          const f = k / n;
          marks.push([
            sx(p[0]) + f * (sx(next[0]) - sx(p[0])),
            sy(p[1]) + f * (sy(next[1]) - sy(p[1])),
          ]);
        }
      }
    });
  }
  const taken: Box[] = [];
  // A dot is 5 px with its ring, and the widths are estimates, so keep a little more than that.
  const onMarks = (b: Box) =>
    marks.filter(([x, y]) => x >= b.x0 - 8 && x <= b.x1 + 8 && y >= b.y0 - 6 && y <= b.y1 + 6)
      .length;
  const inner = plotW - 8;
  /** `text` at a left edge and baseline, moved or cut to stay inside the plot. */
  const labelAt = (full: string, x: number, y: number, room = inner): Label => {
    const text = textWidth(full, size) > room ? fitText(full, room, size) : full;
    const w = Math.min(textWidth(text, size), room);
    const x0 = Math.max(Math.min(x, left + plotW - 4 - w), left + 4);
    return { text, x: x0, y, box: { x0, x1: x0 + w, y0: y - size + 2, y1: y + 2 } };
  };

  // Reference lines carry their label at the right end, above the line.
  const refLabels = refs.map((r) => labelAt(r.label, Infinity, sy(r.y) - 5));
  taken.push(...refLabels.map((l) => l.box));

  // Zone labels: in a corner of each band, or in the middle when the line runs through all of them,
  // chosen together so that they sit on as few marks as possible and never touch each other.
  const zoneOptions = zones.map((z) => {
    const top = sy(Math.min(typeof z.max === 'number' ? z.max : yhi, yhi));
    const bot = sy(Math.max(typeof z.min === 'number' ? z.min : ylo, ylo));
    if (bot - top < size + 1) return [];
    const ys = bot - top >= size + 8 ? [top + size + 1, bot - 4] : [top + size + 1];
    const middle = left + (plotW - textWidth(z.label, size)) / 2;
    const spots: [number, number?][] = [[left + 4], [Infinity], [middle]];
    // A name nearly as wide as the plot cannot step aside. Cut it short (the tooltip has it whole).
    if (textWidth(z.label, size) > inner * 0.7) spots.push([Infinity, inner * 0.7]);
    return spots.flatMap(([x, room], i) =>
      ys.map((y) => {
        const label = labelAt(z.label, x, y, room);
        const clash = taken.filter((o) => near(label.box, o)).length;
        return {
          label,
          cost: onMarks(label.box) + 100 * clash + i + (y === ys[0] ? 0 : 0.5),
        };
      }),
    );
  });
  let best: { cost: number; pick: number[] } = { cost: Infinity, pick: [] };
  const search = (i: number, pick: number[], cost: number) => {
    if (cost >= best.cost) return;
    if (i === zoneOptions.length) {
      best = { cost, pick: pick.slice() };
      return;
    }
    const opts = zoneOptions[i]!;
    if (!opts.length) return search(i + 1, [...pick, -1], cost);
    opts.forEach((o, k) => {
      const clash = pick.filter(
        (pk, j) => pk >= 0 && near(o.label.box, zoneOptions[j]![pk]!.label.box),
      ).length;
      search(i + 1, [...pick, k], cost + o.cost + 100 * clash);
    });
  };
  search(0, [], 0);
  const zoneLabels = zoneOptions.map((opts, i) => {
    const label = opts[best.pick[i] ?? -1]?.label ?? null;
    if (label) taken.push(label.box);
    return label;
  });

  // Span labels: the first of these spots that is clear, else the least crowded.
  const place = (x: number, text: string, baselines: number[]) => {
    const options = baselines.map((y) => labelAt(text, x, y));
    const costs = options.map(
      ({ box }) => onMarks(box) + 100 * taken.filter((o) => near(box, o)).length,
    );
    const label = options[costs.indexOf(Math.min(...costs))]!;
    taken.push(label.box);
    return label;
  };
  const line = size + 5;
  const spanLabels = (spec.spans ?? []).map((s) =>
    place(Math.max(sx(xv(s.x0)), left) + 4, s.label, [
      padTop + size,
      plotBottom - 5,
      padTop + size + line,
      plotBottom - 5 - line,
      padTop + size + 2 * line,
      plotBottom - 5 - 2 * line,
    ]),
  );
  return {
    size,
    zoneLabels,
    spanLabels,
    refLabels,
    padTop,
    plotBottom,
    W,
    H,
    left,
    right,
    plotW,
    xlo,
    xhi,
    ylo,
    yhi,
    sx,
    sy,
    isDate,
    series,
    band,
    zones,
    refs,
    yticks,
    xticks,
    ends,
    xsAll,
    xv,
  };
}

type Layout = NonNullable<ReturnType<typeof lineLayout>>;

function zoneOf(zones: Zone[], v: number): Zone | undefined {
  return zones.find(
    (q) =>
      (q.min === null || q.min === undefined || v >= q.min) &&
      (q.max === null || q.max === undefined || v < q.max),
  );
}

/** The tooltip lines for the x value nearest the pointer, as on the website. */
export function lineTip(spec: LineSpec, L: Layout, best: number, now?: Date): string[] {
  const head = L.isDate
    ? spec.x.period === 'week'
      ? weekLabel(best, now)
      : dayLabel(best, true)
    : (spec.x.labels?.[String(best)] ?? String(best));
  const lines = [head];
  for (const s of L.series) {
    const p = s.pts.find((q) => q[0] === best);
    if (!p) continue;
    lines.push(
      `${s.name}: ${fmt(p[1])} ${spec.y.unit ?? ''}`.trim() +
        (p[2] === 'calc' ? ' (calculated)' : ''),
    );
    const z = zoneOf(L.zones, p[1]);
    if (z) lines.push(`Zone: ${z.label}`);
  }
  if (L.band && spec.band) {
    const b = L.band.find((q) => q[0] === best);
    if (b) lines.push(`${spec.band.name}: ${fmt(b[1])} to ${fmt(b[2])}`);
  }
  // A span's name that had to be cut is whole here.
  (spec.spans ?? []).forEach((s, i) => {
    const inside = best >= L.xv(s.x0) && best <= L.xv(s.x1);
    if (inside && L.spanLabels[i]!.text !== s.label) lines.push(s.label);
  });
  return lines;
}

const LineStatic = memo(function LineStatic({
  spec,
  L,
  palette,
}: {
  spec: LineSpec;
  L: Layout;
  palette: ChartPalette;
}) {
  const { W, H, left, right, sx, sy, ylo, yhi, size, padTop, plotBottom } = L;
  const ordered = L.series
    .slice()
    .sort((a, b) => Number(a.role === 'primary') - Number(b.role === 'primary'));
  return (
    <G>
      {/* Grid first, so zone and span labels sit on top of it. */}
      {L.yticks.map((t) => (
        <G key={`y${t}`}>
          <Line
            x1={left}
            x2={W - right}
            y1={sy(t)}
            y2={sy(t)}
            stroke={palette.grid}
            strokeWidth={1}
          />
          <SvgText
            x={left - 6}
            y={sy(t) + toBaseline(size)}
            fontSize={size}
            fill={palette.textSecondary}
            textAnchor="end"
          >
            {fmtTick(t)}
          </SvgText>
        </G>
      ))}
      {L.zones.map((z, i) => {
        const top = sy(Math.min(typeof z.max === 'number' ? z.max : yhi, yhi));
        const bot = sy(Math.max(typeof z.min === 'number' ? z.min : ylo, ylo));
        if (bot - top <= 0.5) return null;
        const fill = palette.zones[z.level] ?? palette.zones.good!;
        const label = L.zoneLabels[i];
        return (
          <G key={`z${i}`}>
            <Rect
              x={left}
              y={top}
              width={W - left - right}
              height={bot - top}
              fill={fill.color}
              fillOpacity={fill.opacity}
            />
            {label ? (
              <SvgText x={label.x} y={label.y} fontSize={size} fill={palette.textSecondary}>
                {label.text}
              </SvgText>
            ) : null}
          </G>
        );
      })}
      {(spec.spans ?? []).map((s, i) => {
        const x0 = Math.max(sx(L.xv(s.x0)), left);
        const x1 = Math.min(sx(L.xv(s.x1)), W - right);
        if (x1 <= x0) return null;
        const label = L.spanLabels[i]!;
        return (
          <G key={`s${i}`}>
            <Rect
              x={x0}
              y={padTop}
              width={x1 - x0}
              height={plotBottom - padTop}
              fill={palette.span}
            />
            <SvgText x={label.x} y={label.y} fontSize={size} fill={palette.textSecondary}>
              {label.text}
            </SvgText>
          </G>
        );
      })}
      {L.xticks.map((t) => (
        <SvgText
          key={`x${t.t}`}
          x={sx(t.t)}
          y={H - 8}
          fontSize={size}
          fill={palette.textSecondary}
          textAnchor="middle"
        >
          {t.label}
        </SvgText>
      ))}
      {L.band && L.band.length ? (
        <Polygon
          points={
            L.band.map((b) => `${sx(b[0])},${sy(b[2])}`).join(' ') +
            ' ' +
            L.band
              .slice()
              .reverse()
              .map((b) => `${sx(b[0])},${sy(b[1])}`)
              .join(' ')
          }
          fill={palette.band}
        />
      ) : null}
      {L.refs.map((r, i) => (
        <G key={`r${i}`}>
          <Line
            x1={left}
            x2={W - right}
            y1={sy(r.y)}
            y2={sy(r.y)}
            stroke={palette.textSecondary}
            strokeWidth={1}
            strokeDasharray="3 3"
          />
          <SvgText
            x={L.refLabels[i]!.x}
            y={L.refLabels[i]!.y}
            fontSize={size}
            fill={palette.textSecondary}
          >
            {L.refLabels[i]!.text}
          </SvgText>
        </G>
      ))}
      {ordered.map((s, si) => {
        if (!s.pts.length) return null;
        const color = s.role === 'primary' ? palette.series : palette.context;
        const dots = s.markers || s.pts.length <= 16;
        return (
          <G key={`l${si}`}>
            <Polyline
              points={s.pts.map((p) => `${sx(p[0])},${sy(p[1])}`).join(' ')}
              fill="none"
              stroke={color}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            {dots
              ? s.pts.map((p, pi) => {
                  const calc = p[2] === 'calc';
                  return (
                    <Circle
                      key={pi}
                      cx={sx(p[0])}
                      cy={sy(p[1])}
                      r={4}
                      fill={calc ? palette.surface : color}
                      stroke={calc ? color : palette.surface}
                      strokeWidth={calc ? 1.5 : 2}
                      testID={calc ? 'calc-point' : undefined}
                    />
                  );
                })
              : null}
          </G>
        );
      })}
      {L.ends.map((e) => (
        <SvgText
          key={`e${e.name}`}
          x={e.x}
          y={e.y}
          fontSize={size}
          fontWeight="600"
          fill={palette.text}
        >
          {e.text}
        </SvgText>
      ))}
    </G>
  );
});

export function LineChart({ spec, width, now }: { spec: LineSpec; width: number; now?: Date }) {
  const palette = useChartPalette();
  const size = useChartTextSize();
  const L = useMemo(() => lineLayout(spec, width, size), [spec, width, size]);
  const [pointer, setPointer] = useState<Pointer | null>(null);
  if (!L) return null;

  let best: number | null = null;
  if (pointer) {
    const xval = L.xlo + ((pointer.x - L.left) / L.plotW) * (L.xhi - L.xlo);
    best = L.xsAll[0]!;
    for (const x of L.xsAll) if (Math.abs(x - xval) < Math.abs(best - xval)) best = x;
  }
  const tip: Tip | null =
    best !== null && pointer
      ? { x: L.sx(best), y: pointer.y, lines: lineTip(spec, L, best, now) }
      : null;
  const overlay =
    best !== null ? (
      <G>
        <Line
          x1={L.sx(best)}
          x2={L.sx(best)}
          y1={L.padTop}
          y2={L.plotBottom}
          stroke={palette.textSecondary}
          strokeWidth={1}
        />
        {L.series.map((s, i) => {
          const p = s.pts.find((q) => q[0] === best);
          if (!p) return null;
          const color = s.role === 'primary' ? palette.series : palette.context;
          return (
            <Circle
              key={i}
              cx={L.sx(p[0])}
              cy={L.sy(p[1])}
              r={5}
              fill={color}
              stroke={palette.surface}
              strokeWidth={2}
            />
          );
        })}
      </G>
    ) : null;

  return (
    <>
      <Plot
        width={width}
        height={L.H}
        label={spec.title ?? 'Chart'}
        tip={tip}
        onPointer={setPointer}
        overlay={overlay}
        testID={spec.id ? `chart-${spec.id}` : undefined}
      >
        <LineStatic spec={spec} L={L} palette={palette} />
      </Plot>
      {spec.series.length > 1 ? (
        <Legend
          items={spec.series.map((s) => ({
            name: s.name,
            color: s.role === 'primary' ? palette.series : palette.context,
          }))}
        />
      ) : null}
    </>
  );
}
