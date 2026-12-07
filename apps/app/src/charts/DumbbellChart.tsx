import { memo, useMemo, useState } from 'react';
import { Circle, G, Line, Rect, Text as SvgText } from 'react-native-svg';

import { AppText } from '@/components/ui';

import { Legend } from './Legend';
import { chartType, useChartPalette, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import { fmt, niceTicks, textWidth } from './scale';
import type { DumbbellSpec } from './types';

const ROW = 52;
const TOP = 10;

export function dumbbellLayout(spec: DumbbellSpec, width: number) {
  const rows = spec.rows ?? [];
  if (!rows.length) return null;
  const labelW = 96;
  const right = 40;
  const H = TOP + rows.length * ROW + 30;
  const vals = rows.flatMap((r) => [r.a, r.b]).concat(spec.ref ? [spec.ref.value] : []);
  const t = niceTicks(Math.min(...vals) - 8, Math.max(...vals) + 8, width < 420 ? 3 : 4);
  const sx = (v: number) => labelW + ((v - t.lo) / (t.hi - t.lo)) * (width - labelW - right);
  return { rows, labelW, H, W: width, ticks: t.ticks, sx };
}

type Layout = NonNullable<ReturnType<typeof dumbbellLayout>>;

const DumbbellStatic = memo(function DumbbellStatic({
  spec,
  L,
  palette,
}: {
  spec: DumbbellSpec;
  L: Layout;
  palette: ChartPalette;
}) {
  const { sx, H } = L;
  const bottom = TOP + L.rows.length * ROW;
  return (
    <G>
      {L.ticks.map((v) => (
        <G key={v}>
          <Line x1={sx(v)} x2={sx(v)} y1={TOP} y2={bottom} stroke={palette.grid} strokeWidth={1} />
          <SvgText
            x={sx(v)}
            y={H - 8}
            fontSize={chartType.tick}
            fill={palette.textSecondary}
            textAnchor="middle"
          >
            {fmt(v)}
          </SvgText>
        </G>
      ))}
      {spec.ref ? (
        <Line
          x1={sx(spec.ref.value)}
          x2={sx(spec.ref.value)}
          y1={TOP}
          y2={bottom}
          stroke={palette.textSecondary}
          strokeWidth={1}
          strokeDasharray="3 3"
        />
      ) : null}
      {L.rows.map((r, i) => {
        const y = TOP + i * ROW + ROW / 2;
        const xa = sx(r.a);
        const xb = sx(r.b);
        // Values above the dots, or beside them when the two are too close to share the row.
        const close =
          Math.abs(xb - xa) <
          (textWidth(fmt(r.a), chartType.label, true) +
            textWidth(fmt(r.b), chartType.label, true)) /
            2 +
            8;
        const lo = Math.min(xa, xb) === xa ? 'a' : 'b';
        const label = (v: number, x: number, which: 'a' | 'b') =>
          close ? (
            <SvgText
              x={which === lo ? x - 10 : x + 10}
              y={y + 4}
              fontSize={chartType.label}
              fontWeight="600"
              fill={palette.text}
              textAnchor={which === lo ? 'end' : 'start'}
            >
              {fmt(v)}
            </SvgText>
          ) : (
            <SvgText
              x={x}
              y={y - 11}
              fontSize={chartType.label}
              fontWeight="600"
              fill={palette.text}
              textAnchor="middle"
            >
              {fmt(v)}
            </SvgText>
          );
        return (
          <G key={r.label}>
            <SvgText x={0} y={y - 2} fontSize={chartType.cat} fill={palette.text}>
              {r.label}
            </SvgText>
            <SvgText x={0} y={y + 14} fontSize={chartType.tick} fill={palette.textSecondary}>
              {r.note ?? ''}
            </SvgText>
            <Line
              x1={xa}
              x2={xb}
              y1={y}
              y2={y}
              stroke={palette.series}
              strokeOpacity={0.45}
              strokeWidth={3}
            />
            <Circle
              cx={xa}
              cy={y}
              r={6}
              fill={palette.context}
              stroke={palette.surface}
              strokeWidth={2}
            />
            <Circle
              cx={xb}
              cy={y}
              r={6}
              fill={palette.series}
              stroke={palette.surface}
              strokeWidth={2}
            />
            {label(r.a, xa, 'a')}
            {label(r.b, xb, 'b')}
          </G>
        );
      })}
    </G>
  );
});

export function DumbbellChart({ spec, width }: { spec: DumbbellSpec; width: number }) {
  const palette = useChartPalette();
  const L = useMemo(() => dumbbellLayout(spec, width), [spec, width]);
  const [pointer, setPointer] = useState<Pointer | null>(null);
  if (!L) return null;
  const i = pointer ? Math.floor((pointer.y - TOP) / ROW) : -1;
  const r = i >= 0 ? L.rows[i] : undefined;
  const tip: Tip | null =
    r && pointer
      ? {
          x: pointer.x,
          y: TOP + i * ROW + 4,
          lines: [
            r.label,
            `${spec.names[0]}: ${fmt(r.a)}`,
            `${spec.names[1]}: ${fmt(r.b)}`,
            r.note ?? '',
          ],
        }
      : null;
  return (
    <>
      <Plot
        width={width}
        height={L.H}
        label={spec.title ?? 'Chart'}
        tip={tip}
        onPointer={setPointer}
        testID={spec.id ? `chart-${spec.id}` : undefined}
        overlay={
          r ? (
            <Rect x={0} y={TOP + i * ROW} width={width} height={ROW} fill={palette.span} rx={4} />
          ) : null
        }
      >
        <DumbbellStatic spec={spec} L={L} palette={palette} />
      </Plot>
      <Legend
        items={[
          { name: spec.names[0], color: palette.context },
          { name: spec.names[1], color: palette.series },
        ]}
      />
      {spec.ref ? (
        <AppText variant="caption" tone="secondary">
          {`Dashed line: ${spec.ref.label}`}
        </AppText>
      ) : null}
    </>
  );
}
