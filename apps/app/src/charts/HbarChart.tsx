import { memo, useMemo, useState } from 'react';
import { G, Line, Path, Rect, Text as SvgText } from 'react-native-svg';

import { AppText } from '@/components/ui';

import { chartType, useChartPalette, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import { fitText, fmt, textWidth } from './scale';
import type { HbarRow, HbarSpec } from './types';

/**
 * Plain rows, or tiered rows (level 0 is a group, level 1 a food in it). Rows marked `few` are
 * small samples and drawn lighter. Exported for tests.
 */
export function hbarLayout(spec: HbarSpec, width: number) {
  const rows = spec.rows ?? [];
  if (!rows.length) return null;
  const tiered = rows.some((r) => r.level !== null && r.level !== undefined);
  const labelW = Math.min(tiered ? 230 : 170, Math.max(110, width * (tiered ? 0.42 : 0.32)));
  const right = width < 420 ? 64 : 92;
  const top = 8;
  const heights = rows.map((r) => (tiered && r.level === 1 ? 26 : 32));
  const gaps = rows.map((r, i) => (tiered && r.level === 0 && i > 0 ? 10 : 0));
  const plotH = heights.reduce((a, h, i) => a + h + gaps[i]!, 0);
  const refValue = typeof spec.ref?.value === 'number' ? spec.ref.value : 0;
  const max = Math.max(...rows.map((r) => r.value), refValue) * 1.05 || 1;
  const sx = (v: number) => labelW + (v / max) * (width - labelW - right);
  let y = top;
  const placed = rows.map((r, i) => {
    y += gaps[i]!;
    const at = { row: r, y, h: heights[i]! };
    y += heights[i]!;
    return at;
  });
  return { rows: placed, tiered, labelW, right, top, plotH, H: top + plotH + 26, W: width, sx };
}

type Layout = NonNullable<ReturnType<typeof hbarLayout>>;

export function hbarTip(r: HbarRow): string[] {
  const lines = [
    r.label,
    `Median rise: ${fmt(r.value)} mg/dL`,
    [r.note, r.detail].filter(Boolean).join(', '),
  ];
  if (r.group) lines.push(`Group: ${r.group}`);
  if (r.few) lines.push('Small sample, read as an example');
  return lines;
}

const HbarStatic = memo(function HbarStatic({
  spec,
  L,
  palette,
}: {
  spec: HbarSpec;
  L: Layout;
  palette: ChartPalette;
}) {
  const { labelW, tiered, W, sx } = L;
  return (
    <G>
      {L.rows.map(({ row: r, y, h: rowH }, i) => {
        const child = tiered && r.level === 1;
        const lx = tiered ? (child ? 14 : 0) : labelW - 8;
        const size = child ? chartType.child : chartType.cat;
        const w = Math.max(sx(r.value) - labelW, 2);
        const h = rowH - (child ? 8 : 10);
        const by = y + (rowH - h) / 2;
        const opacity = r.few ? 0.28 : child ? 0.6 : 1;
        const flat = Math.max(w - 4, 0);
        const value = fmt(r.value);
        const valueX = labelW + w + 6;
        const noteX = valueX + textWidth(value, size, true) + 8;
        const showNote = r.note && noteX + textWidth(r.note, chartType.tick) <= W;
        return (
          <G key={i}>
            <SvgText
              x={lx}
              y={y + rowH / 2 + 4}
              fontSize={size}
              fontWeight={tiered && !child ? '600' : '400'}
              fill={palette.text}
              textAnchor={tiered ? 'start' : 'end'}
            >
              {tiered ? fitText(r.label, labelW - lx - 10, size) : r.label}
            </SvgText>
            {/* Anchored at the baseline, 4 px rounded at the data end. */}
            <Path
              d={`M${labelW},${by} h${flat} a4,4 0 0 1 4,4 v${h - 8} a4,4 0 0 1 -4,4 h${-flat} z`}
              fill={palette.series}
              fillOpacity={opacity}
              testID={r.few ? 'bar-few' : undefined}
            />
            <SvgText
              x={valueX}
              y={y + rowH / 2 + 4}
              fontSize={child ? chartType.child : chartType.label}
              fontWeight="600"
              fill={palette.text}
            >
              {value}
            </SvgText>
            {showNote ? (
              <SvgText
                x={noteX}
                y={y + rowH / 2 + 4}
                fontSize={chartType.tick}
                fill={palette.textSecondary}
              >
                {r.note}
              </SvgText>
            ) : null}
          </G>
        );
      })}
      {spec.ref && typeof spec.ref.value === 'number' ? (
        <G>
          {/* One piece per row, with a gap where it would cross the row's value or note. */}
          {L.rows.map(({ row: r, y, h: rowH }, i) => {
            const x = sx(spec.ref!.value as number);
            const child = tiered && r.level === 1;
            const size = child ? chartType.child : chartType.cat;
            const textX = labelW + Math.max(sx(r.value) - labelW, 2) + 6;
            const textEnd =
              textX +
              textWidth(fmt(r.value), size, true) +
              (r.note ? 8 + textWidth(r.note, chartType.tick) : 0);
            const prev = L.rows[i - 1];
            const y0 = prev ? prev.y + prev.h : L.top;
            const crosses = x >= textX - 3 && x <= textEnd + 3;
            return (
              <G key={`ref${i}`}>
                <Line
                  x1={x}
                  x2={x}
                  y1={y0}
                  y2={crosses ? y + 4 : y + rowH}
                  stroke={palette.textSecondary}
                  strokeWidth={1}
                  strokeDasharray="3 3"
                />
                {crosses ? (
                  <Line
                    x1={x}
                    x2={x}
                    y1={y + rowH - 4}
                    y2={y + rowH}
                    stroke={palette.textSecondary}
                    strokeWidth={1}
                    strokeDasharray="3 3"
                  />
                ) : null}
              </G>
            );
          })}
          <SvgText
            x={Math.min(
              Math.max(sx(spec.ref.value), textWidth(spec.ref.label, chartType.annot) / 2),
              W - textWidth(spec.ref.label, chartType.annot) / 2,
            )}
            y={L.H - 6}
            fontSize={chartType.annot}
            fill={palette.textSecondary}
            textAnchor="middle"
          >
            {spec.ref.label}
          </SvgText>
        </G>
      ) : null}
    </G>
  );
});

export function HbarChart({ spec, width }: { spec: HbarSpec; width: number }) {
  const palette = useChartPalette();
  const L = useMemo(() => hbarLayout(spec, width), [spec, width]);
  const [pointer, setPointer] = useState<Pointer | null>(null);
  if (!L) return null;
  const hit = pointer ? L.rows.find((r) => pointer.y >= r.y && pointer.y < r.y + r.h) : undefined;
  const tip: Tip | null =
    hit && pointer ? { x: pointer.x, y: hit.y, lines: hbarTip(hit.row) } : null;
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
          hit ? (
            <Rect x={0} y={hit.y} width={width} height={hit.h} fill={palette.span} rx={4} />
          ) : null
        }
      >
        <HbarStatic spec={spec} L={L} palette={palette} />
      </Plot>
      {spec.legend_note ? (
        <AppText variant="caption" tone="secondary">
          {spec.legend_note}
        </AppText>
      ) : null}
    </>
  );
}
