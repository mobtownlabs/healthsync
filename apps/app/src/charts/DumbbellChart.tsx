import { memo, useMemo, useState } from 'react';
import { Circle, G, Line, Rect, Text as SvgText } from 'react-native-svg';

import { AppText } from '@/components/ui';

import { Legend } from './Legend';
import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import { fitText, fmt, niceTicks, textWidth, toBaseline } from './scale';
import type { DumbbellSpec } from './types';

const TOP = 10;

export function dumbbellLayout(spec: DumbbellSpec, width: number, size: number = TEXT_SIZE) {
  if (!spec.rows?.length) return null;
  const larger = size / TEXT_SIZE;
  const widest = Math.max(
    ...spec.rows.flatMap((r) => [r.label, r.note ?? '']).map((text) => textWidth(text, size)),
  );
  const labelW = Math.max(96, Math.min(widest + 12, width * 0.4));
  const rows = spec.rows.map((r) => ({
    ...r,
    label: fitText(r.label, labelW - 8, size),
    note: fitText(r.note ?? '', labelW - 8, size),
  }));
  const right = 40;
  const rowH = Math.round(52 * larger);
  const H = TOP + rows.length * rowH + size + 17;
  const vals = rows.flatMap((r) => [r.a, r.b]).concat(spec.ref ? [spec.ref.value] : []);
  const t = niceTicks(
    Math.min(...vals) - 8,
    Math.max(...vals) + 8,
    width < 420 ? (larger > 1.3 ? 2 : 3) : 4,
  );
  const sx = (v: number) => labelW + ((v - t.lo) / (t.hi - t.lo)) * (width - labelW - right);
  return { rows, rowH, labelW, H, W: width, ticks: t.ticks, sx, size };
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
  const { sx, H, rowH, size } = L;
  const bottom = TOP + L.rows.length * rowH;
  const refX = spec.ref ? sx(spec.ref.value) : null;
  return (
    <G>
      {L.ticks.map((v) => (
        <G key={v}>
          <Line x1={sx(v)} x2={sx(v)} y1={TOP} y2={bottom} stroke={palette.grid} strokeWidth={1} />
          <SvgText
            x={sx(v)}
            y={H - 8}
            fontSize={size}
            fill={palette.textSecondary}
            textAnchor="middle"
          >
            {fmt(v)}
          </SvgText>
        </G>
      ))}
      {refX !== null ? (
        <Line
          x1={refX}
          x2={refX}
          y1={TOP}
          y2={bottom}
          stroke={palette.textSecondary}
          strokeWidth={1}
          strokeDasharray="3 3"
        />
      ) : null}
      {L.rows.map((r, i) => {
        const y = TOP + i * rowH + rowH / 2;
        const xa = sx(r.a);
        const xb = sx(r.b);
        // Values above the dots, or beside them when the two are too close to share the row.
        const close =
          Math.abs(xb - xa) <
          (textWidth(fmt(r.a), size, true) + textWidth(fmt(r.b), size, true)) / 2 + 8;
        const lo = Math.min(xa, xb) === xa ? 'a' : 'b';
        const label = (v: number, x: number, which: 'a' | 'b') => {
          const w = textWidth(fmt(v), size, true);
          const x0 = !close ? x - w / 2 : which === lo ? x - 10 - w : x + 10;
          const base = close ? y + toBaseline(size) : y - 11;
          const onRef = refX !== null && refX > x0 - 3 && refX < x0 + w + 3;
          return (
            <G>
              {onRef ? (
                // The dashed line stops where it would run through the number.
                <Rect
                  x={refX - 1}
                  y={base - size}
                  width={2}
                  height={size + 3}
                  fill={palette.surface}
                />
              ) : null}
              <SvgText
                x={x0 + w / 2}
                y={base}
                fontSize={size}
                fontWeight="600"
                fill={palette.text}
                textAnchor="middle"
              >
                {fmt(v)}
              </SvgText>
            </G>
          );
        };
        return (
          <G key={r.label}>
            <SvgText x={0} y={y - 2} fontSize={size} fill={palette.text}>
              {r.label}
            </SvgText>
            <SvgText x={0} y={y + size + 1} fontSize={size} fill={palette.textSecondary}>
              {r.note}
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
  const size = useChartTextSize();
  const L = useMemo(() => dumbbellLayout(spec, width, size), [spec, width, size]);
  const [pointer, setPointer] = useState<Pointer | null>(null);
  if (!L) return null;
  const i = pointer ? Math.floor((pointer.y - TOP) / L.rowH) : -1;
  const r = i >= 0 ? spec.rows[i] : undefined;
  const tip: Tip | null =
    r && pointer
      ? {
          x: pointer.x,
          y: TOP + i * L.rowH + 4,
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
            <Rect
              x={0}
              y={TOP + i * L.rowH}
              width={width}
              height={L.rowH}
              fill={palette.span}
              rx={4}
            />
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
