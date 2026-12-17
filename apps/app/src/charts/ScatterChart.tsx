import { memo, useMemo, useState } from 'react';
import { Circle, G, Line, Text as SvgText } from 'react-native-svg';

import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import { fmt, niceTicks, textWidth, thinTicks, toBaseline } from './scale';
import type { ScatterSpec } from './types';

const HEIGHT = 280;

export function scatterLayout(spec: ScatterSpec, width: number, size: number = TEXT_SIZE) {
  const pts = spec.points ?? [];
  if (!pts.length) return null;
  const xt = niceTicks(0, Math.max(...pts.map((p) => p.x)), width < 420 ? 4 : 5);
  const yt = niceTicks(Math.min(0, ...pts.map((p) => p.y)), Math.max(...pts.map((p) => p.y)), 4);
  const H = Math.round(HEIGHT * (1 + (size / TEXT_SIZE - 1) / 2));
  const left = Math.max(44, ...yt.ticks.map((t) => textWidth(fmt(t), size) + 8));
  const right = 20;
  // The y axis names its unit above the plot, the x axis under its numbers.
  const top = size + 14;
  const bottom = 2 * size + 16;
  const sx = (x: number) => left + ((x - xt.lo) / (xt.hi - xt.lo)) * (width - left - right);
  const sy = (y: number) => top + (1 - (y - yt.lo) / (yt.hi - yt.lo)) * (H - top - bottom);
  const xticks = thinTicks(
    xt.ticks.map((t) => ({ t, label: fmt(t) })),
    sx,
    size,
  );
  return { pts, xt, xticks, yt, sx, sy, W: width, H, left, right, top, size };
}

type Layout = NonNullable<ReturnType<typeof scatterLayout>>;

export function scatterTip(p: ScatterSpec['points'][number]): string[] {
  return [p.label, `${fmt(p.x)} g carbs, rise ${fmt(p.y)} mg/dL`, (p.when ?? '').replace('T', ' ')];
}

const ScatterStatic = memo(function ScatterStatic({
  spec,
  L,
  palette,
}: {
  spec: ScatterSpec;
  L: Layout;
  palette: ChartPalette;
}) {
  const { sx, sy, xt, yt, W, H, left, right, top, size } = L;
  return (
    <G>
      {yt.ticks.map((t) => (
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
            {fmt(t)}
          </SvgText>
        </G>
      ))}
      {L.xticks.map(({ t, label }) => (
        <SvgText
          key={`x${t}`}
          x={sx(t)}
          y={H - size - 9}
          fontSize={size}
          fill={palette.textSecondary}
          textAnchor="middle"
        >
          {label}
        </SvgText>
      ))}
      <SvgText
        x={W - right}
        y={H - 4}
        fontSize={size}
        fill={palette.textSecondary}
        textAnchor="end"
      >
        {spec.x.unit}
      </SvgText>
      <SvgText x={left} y={top - toBaseline(size) - 5} fontSize={size} fill={palette.textSecondary}>
        {spec.y.unit}
      </SvgText>
      {spec.trend ? (
        <Line
          x1={sx(xt.lo)}
          x2={sx(xt.hi)}
          y1={sy(spec.trend.intercept + spec.trend.slope * xt.lo)}
          y2={sy(spec.trend.intercept + spec.trend.slope * xt.hi)}
          stroke={palette.textSecondary}
          strokeWidth={1}
          strokeDasharray="3 3"
          testID="trend-line"
        />
      ) : null}
      {L.pts.map((p, i) => (
        <Circle
          key={i}
          cx={sx(p.x)}
          cy={sy(p.y)}
          r={4}
          fill={palette.series}
          fillOpacity={0.75}
          stroke={palette.surface}
          strokeWidth={1}
        />
      ))}
    </G>
  );
});

export function ScatterChart({ spec, width }: { spec: ScatterSpec; width: number }) {
  const palette = useChartPalette();
  const size = useChartTextSize();
  const L = useMemo(() => scatterLayout(spec, width, size), [spec, width, size]);
  const [pointer, setPointer] = useState<Pointer | null>(null);
  if (!L) return null;
  // The nearest point within reach of a finger.
  let hit: ScatterSpec['points'][number] | undefined;
  if (pointer) {
    let bestD = 24 * 24;
    for (const p of L.pts) {
      const d = (L.sx(p.x) - pointer.x) ** 2 + (L.sy(p.y) - pointer.y) ** 2;
      if (d < bestD) {
        bestD = d;
        hit = p;
      }
    }
  }
  const tip: Tip | null = hit ? { x: L.sx(hit.x), y: L.sy(hit.y), lines: scatterTip(hit) } : null;
  return (
    <Plot
      width={width}
      height={L.H}
      label={spec.title ?? 'Chart'}
      tip={tip}
      onPointer={setPointer}
      testID={spec.id ? `chart-${spec.id}` : undefined}
      overlay={
        hit ? (
          <Circle
            cx={L.sx(hit.x)}
            cy={L.sy(hit.y)}
            r={6}
            fill={palette.series}
            stroke={palette.surface}
            strokeWidth={2}
          />
        ) : null
      }
    >
      <ScatterStatic spec={spec} L={L} palette={palette} />
    </Plot>
  );
}
