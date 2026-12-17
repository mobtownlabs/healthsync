import { memo, useMemo, useState } from 'react';
import { G, Line, Path, Rect, Text as SvgText } from 'react-native-svg';

import { AppText } from '@/components/ui';

import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from './palette';
import { Plot, type Pointer, type Tip } from './Plot';
import { fitText, fmt, textWidth, toBaseline } from './scale';
import type { HbarRow, HbarSpec } from './types';

/**
 * Plain rows, or tiered rows (level 0 is a group, level 1 a food in it). Rows marked `few` are
 * small samples and drawn lighter. With larger text on a phone each name goes above its bar, where it
 * has the whole width. Exported for tests.
 */
export function hbarLayout(spec: HbarSpec, width: number, size: number = TEXT_SIZE) {
  const rows = spec.rows ?? [];
  if (!rows.length) return null;
  const tiered = rows.some((r) => r.level !== null && r.level !== undefined);
  const larger = size / TEXT_SIZE;
  const stacked = width < 420 && larger > 1.1;
  const labelW = stacked
    ? 0
    : Math.min(tiered ? 230 : 170, Math.max(110, width * (tiered ? 0.42 : 0.32))) * larger;
  const right = (width < 420 ? 64 : 92) * larger;
  const top = 8;
  const nameH = size * 1.35;
  const barHeight = (r: HbarRow) => (tiered && r.level === 1 ? 18 : 22);
  const heights = rows.map((r) =>
    stacked ? nameH + barHeight(r) + 10 : Math.round((tiered && r.level === 1 ? 26 : 32) * larger),
  );
  const gaps = rows.map((r, i) => (tiered && r.level === 0 && i > 0 ? 10 : 0));
  const plotH = heights.reduce((a, h, i) => a + h + gaps[i]!, 0);
  const refValue = typeof spec.ref?.value === 'number' ? spec.ref.value : 0;
  const max = Math.max(...rows.map((r) => r.value), refValue) * 1.05 || 1;
  const sx = (v: number) => labelW + (v / max) * (width - labelW - right);
  let y = top;
  const placed = rows.map((r, i) => {
    y += gaps[i]!;
    const h = heights[i]!;
    const child = tiered && r.level === 1;
    const barH = stacked ? barHeight(r) : h - (child ? 8 : 10);
    const barY = stacked ? y + nameH : y + (h - barH) / 2;
    const barW = Math.max(sx(r.value) - labelW, 2);
    const textY = barY + barH / 2 + toBaseline(size);
    const bold = (tiered || stacked) && !child;
    const labelX = tiered ? (child ? 14 : 0) : stacked ? 0 : labelW - 8;
    const room = stacked ? width - labelX : tiered ? labelW - labelX - 10 : labelW - 8;
    const label = fitText(r.label, room, size, bold);
    const valueX = labelW + barW + 6;
    const noteX = valueX + textWidth(fmt(r.value), size, true) + 8;
    const noteEnd = noteX + textWidth(r.note ?? '', size);
    const note = r.note && noteEnd <= width ? r.note : null;
    // Where the reference line has to make room for text, from and to in x and y.
    const texts = [
      { x0: valueX - 3, x1: (note ? noteEnd : noteX - 8) + 3, y0: barY, y1: barY + barH },
    ];
    if (stacked) {
      const x1 = labelX + textWidth(label, size, bold) + 3;
      texts.unshift({ x0: 0, x1, y0: y, y1: y + nameH });
    }
    const at = {
      row: r,
      y,
      h,
      child,
      bold,
      label,
      labelX,
      labelY: stacked ? y + size : textY,
      barY,
      barH,
      barW,
      valueX,
      textY,
      noteX,
      note,
      texts,
    };
    y += h;
    return at;
  });
  const startLabels = tiered || stacked;
  const H = top + plotH + size + 13;
  return { rows: placed, startLabels, labelW, right, top, plotH, H, W: width, sx, size };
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
  const { labelW, startLabels, W, sx, size } = L;
  const refX = typeof spec.ref?.value === 'number' ? sx(spec.ref.value) : null;
  return (
    <G>
      {L.rows.map((p, i) => {
        const { row: r, child, barY, barH } = p;
        const flat = Math.max(p.barW - 4, 0);
        return (
          <G key={i}>
            <SvgText
              x={p.labelX}
              y={p.labelY}
              fontSize={size}
              fontWeight={p.bold ? '600' : '400'}
              fill={palette.text}
              textAnchor={startLabels ? 'start' : 'end'}
            >
              {p.label}
            </SvgText>
            {/* Anchored at the baseline, 4 px rounded at the data end. */}
            <Path
              d={`M${labelW},${barY} h${flat} a4,4 0 0 1 4,4 v${barH - 8} a4,4 0 0 1 -4,4 h${-flat} z`}
              fill={palette.series}
              fillOpacity={r.few ? 0.28 : child ? 0.6 : 1}
              testID={r.few ? 'bar-few' : undefined}
            />
            <SvgText x={p.valueX} y={p.textY} fontSize={size} fontWeight="600" fill={palette.text}>
              {fmt(r.value)}
            </SvgText>
            {p.note ? (
              <SvgText x={p.noteX} y={p.textY} fontSize={size} fill={palette.textSecondary}>
                {p.note}
              </SvgText>
            ) : null}
          </G>
        );
      })}
      {spec.ref && refX !== null ? (
        <G>
          {/* One piece per row, with a gap where it would cross the row's text. */}
          {L.rows.map((p, i) => {
            const prev = L.rows[i - 1];
            const pieces: [number, number][] = [];
            let from = prev ? prev.y + prev.h : L.top;
            for (const t of p.texts) {
              if (refX < t.x0 || refX > t.x1) continue;
              if (t.y0 > from) pieces.push([from, t.y0]);
              from = t.y1;
            }
            if (p.y + p.h > from) pieces.push([from, p.y + p.h]);
            return pieces.map(([y1, y2]) => (
              <Line
                key={`ref${i}-${y1}`}
                x1={refX}
                x2={refX}
                y1={y1}
                y2={y2}
                stroke={palette.textSecondary}
                strokeWidth={1}
                strokeDasharray="3 3"
              />
            ));
          })}
          <SvgText
            x={Math.min(
              Math.max(refX, textWidth(spec.ref.label, size) / 2),
              W - textWidth(spec.ref.label, size) / 2,
            )}
            y={L.H - 6}
            fontSize={size}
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
  const size = useChartTextSize();
  const L = useMemo(() => hbarLayout(spec, width, size), [spec, width, size]);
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
