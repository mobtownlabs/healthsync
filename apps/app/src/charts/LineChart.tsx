import { memo, useMemo, useState } from 'react';
import { Circle, G, Line, Polygon, Polyline, Rect, Text as SvgText } from 'react-native-svg';

import { Legend } from './Legend';
import { chartType, useChartPalette, ZONE_FILL, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import {
  DAY_MS,
  dateTicks,
  dayLabel,
  fmt,
  fmtTick,
  niceTicks,
  parseDay,
  spreadLabels,
  textWidth,
  weekLabel,
  type Tick,
} from './scale';
import type { LineSpec, Zone } from './types';

const PAD = { top: 18, right: 64, bottom: 30, left: 44 };
const HEIGHT = 240;

type Pt = [number, number, unknown?];

/** Everything about a line chart that does not depend on the pointer. Exported for tests. */
export function lineLayout(spec: LineSpec, width: number) {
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
  const H = HEIGHT;
  const many = series.length > 1;
  const endLabel = (s: (typeof series)[number]) =>
    fmt(s.pts[s.pts.length - 1]![1]) + (many ? ` ${s.name.toLowerCase()}` : '');
  // Room on the right for the end-of-line labels, but never more than a third of the width.
  const right = Math.min(
    Math.max(
      PAD.right,
      ...series
        .filter((s) => s.pts.length)
        .map((s) => textWidth(endLabel(s), chartType.label, true) + 14),
    ),
    Math.max(PAD.right, W / 3),
  );
  const left = PAD.left;
  const plotW = Math.max(W - left - right, 10);
  const sx = (x: number) => left + ((x - xlo) / (xhi - xlo)) * plotW;
  const sy = (y: number) => PAD.top + (1 - (y - ylo) / (yhi - ylo)) * (H - PAD.top - PAD.bottom);

  let xticks: Tick[];
  if (isDate) xticks = dateTicks(xlo, xhi, plotW);
  else
    xticks = (spec.x.ticks ?? []).map((t) => ({
      t,
      label: spec.x.labels?.[String(t)] ?? String(t),
    }));
  // Drop x labels that would overlap the one before.
  const kept: Tick[] = [];
  for (const t of xticks) {
    const prev = kept[kept.length - 1];
    const w = textWidth(t.label, chartType.tick);
    if (prev && sx(t.t) - w / 2 < sx(prev.t) + textWidth(prev.label, chartType.tick) / 2 + 6)
      continue;
    kept.push(t);
  }

  const drawn = series.filter((s) => s.pts.length);
  const endYs = spreadLabels(
    drawn.map((s) => sy(s.pts[s.pts.length - 1]![1]) + 4),
    chartType.label + 2,
    PAD.top,
    H - PAD.bottom + 6,
  );
  const ends = drawn.map((s, i) => {
    const last = s.pts[s.pts.length - 1]!;
    return { name: s.name, x: sx(last[0]) + 7, y: endYs[i]!, text: endLabel(s) };
  });
  const xsAll = [...new Set(all.map((p) => p[0]))].sort((a, b) => a - b);

  // Zone and span labels go where they do not sit on the line or on each other.
  type Box = { x0: number; x1: number; y0: number; y1: number };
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
  const near = (b: Box, o: Box) => b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 + 8 && b.y1 + 8 > o.y0;
  const onMarks = (b: Box) =>
    marks.filter(([x, y]) => x >= b.x0 - 5 && x <= b.x1 + 5 && y >= b.y0 - 5 && y <= b.y1 + 5)
      .length;
  const boxAt = (x: number, text: string, size: number, y: number): Box => ({
    x0: x,
    x1: x + textWidth(text, size),
    y0: y - size + 2,
    y1: y + 2,
  });

  // Zone labels: the top or the bottom of each band, chosen together so that they sit on as few
  // marks as possible and never touch each other.
  const zoneOptions = zones.map((z) => {
    const top = sy(Math.min(typeof z.max === 'number' ? z.max : yhi, yhi));
    const bot = sy(Math.max(typeof z.min === 'number' ? z.min : ylo, ylo));
    if (bot - top < 13) return [];
    const ys = bot - top >= 28 ? [top + 12, bot - 4] : [top + 12];
    return ys.map((y) => ({ y, box: boxAt(left + 4, z.label, chartType.zone, y) }));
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
      const clash = pick.filter((pk, j) => pk >= 0 && near(o.box, zoneOptions[j]![pk]!.box)).length;
      search(i + 1, [...pick, k], cost + onMarks(o.box) + 100 * clash + k * 0.5);
    });
  };
  search(0, [], 0);
  const zoneLabels = zoneOptions.map((opts, i) => {
    const o = opts[best.pick[i] ?? -1];
    if (!o) return null;
    taken.push(o.box);
    return o.y;
  });

  // Span labels: the first of these spots that is clear, else the least crowded.
  const place = (x: number, text: string, size: number, baselines: number[]) => {
    const boxes = baselines.map((y) => boxAt(x, text, size, y));
    const costs = boxes.map((b) => onMarks(b) + 100 * taken.filter((o) => near(b, o)).length);
    const i = costs.indexOf(Math.min(...costs));
    taken.push(boxes[i]!);
    return baselines[i]!;
  };
  const plotBottom = H - PAD.bottom;
  const spanLabels = (spec.spans ?? []).map((s) =>
    place(Math.max(sx(xv(s.x0)), left) + 4, s.label, chartType.annot, [
      PAD.top + 12,
      plotBottom - 5,
      PAD.top + 26,
    ]),
  );
  return {
    zoneLabels,
    spanLabels,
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
    yticks: yt.ticks.filter((t) => t >= ylo && t <= yhi),
    xticks: kept,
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
  const { W, H, left, right, sx, sy, ylo, yhi } = L;
  const plotBottom = H - PAD.bottom;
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
            y={sy(t) + 4}
            fontSize={chartType.tick}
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
        const fill = ZONE_FILL[z.level] ?? ZONE_FILL.good!;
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
            {L.zoneLabels[i] !== null && L.zoneLabels[i] !== undefined ? (
              <SvgText
                x={left + 4}
                y={L.zoneLabels[i]}
                fontSize={chartType.zone}
                fill={palette.textSecondary}
              >
                {z.label}
              </SvgText>
            ) : null}
          </G>
        );
      })}
      {(spec.spans ?? []).map((s, i) => {
        const x0 = Math.max(sx(L.xv(s.x0)), left);
        const x1 = Math.min(sx(L.xv(s.x1)), W - right);
        if (x1 <= x0) return null;
        return (
          <G key={`s${i}`}>
            <Rect
              x={x0}
              y={PAD.top}
              width={x1 - x0}
              height={plotBottom - PAD.top}
              fill={palette.span}
            />
            <SvgText
              x={x0 + 4}
              y={L.spanLabels[i]}
              fontSize={chartType.annot}
              fill={palette.textSecondary}
            >
              {s.label}
            </SvgText>
          </G>
        );
      })}
      {L.xticks.map((t) => (
        <SvgText
          key={`x${t.t}`}
          x={sx(t.t)}
          y={H - 8}
          fontSize={chartType.tick}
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
            x={W - right}
            y={sy(r.y) - 5}
            fontSize={chartType.annot}
            fill={palette.textSecondary}
            textAnchor="end"
          >
            {r.label}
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
          fontSize={chartType.label}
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
  const L = useMemo(() => lineLayout(spec, width), [spec, width]);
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
          y1={PAD.top}
          y2={L.H - PAD.bottom}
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
