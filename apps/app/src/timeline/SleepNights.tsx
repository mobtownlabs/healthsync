import { useMemo, useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { GestureDetector } from 'react-native-gesture-handler';
import { G, Line, Rect, Text as SvgText } from 'react-native-svg';

import type { Timeline } from '@/api/types';
import { Legend } from '@/charts/Legend';
import { TEXT_SIZE, useChartPalette, useChartTextSize, type ChartPalette } from '@/charts/palette';
import { Plot, type Pointer, type Tip } from '@/charts/Plot';
import { DAY_MS, dayLabel, thinTicks, toBaseline } from '@/charts/scale';
import { space } from '@/theme';

import { clock, hoursText, parseLocal, timeTicks } from './format';
import { chartFrame } from './TimeChart';
import { useTimeGestures } from './useTimeGestures';
import type { Win } from './window';

/** The 7 to 9 hour band sits behind tall stage bars, so light mode draws it stronger than other
 * zones. Dark mode's zone step is already strong enough. */
const SLEEP_ZONE_BOOST = { light: 1.6, dark: 1 } as const;

const HEALTHY = { lo: 7, hi: 9 };
const PAD_TOP = 8;

const SOURCES: Record<string, string> = {
  oura: 'Oura',
  garmin: 'Garmin',
  apple_health: 'Apple Health',
  health_connect: 'Health Connect',
};

export const sourceName = (s: string) => SOURCES[s] ?? s.replace(/_/g, ' ');

/**
 * The stage colours: categorical slots 1, 2 and 3 in order (validated as adjacent pairs in both
 * modes), and the context grey for a night whose source recorded no stages.
 */
function stageColors(palette: ChartPalette) {
  return {
    deep: palette.series,
    rem: palette.meal,
    light: palette.workout,
    total: palette.context,
  };
}

type Night = Timeline['sleep'][number] & { hours: number };
type StageColors = ReturnType<typeof stageColors>;

const GAP = 2;

/**
 * One night's bar, its height the hours asleep. Deep sleep sits at the bottom, then REM, then the
 * rest (light), with a 2 px gap between them. A night with no stages is one grey bar.
 */
function NightBar({
  night,
  x,
  width,
  bottom,
  sy,
  colors,
}: {
  night: Night;
  x: number;
  width: number;
  bottom: number;
  sy: (h: number) => number;
  colors: StageColors;
}) {
  const top = sy(night.hours);
  const r = Math.min(4, width / 2, bottom - top);
  if (night.deep_hours === null || night.rem_hours === null) {
    return (
      <G>
        <Rect
          x={x}
          y={top}
          width={width}
          height={bottom - top}
          rx={r}
          fill={colors.total}
          testID={`sleep-total-${night.day}`}
        />
        <Rect x={x} y={bottom - r} width={width} height={r} fill={colors.total} />
      </G>
    );
  }
  const deep = Math.min(night.deep_hours, night.hours);
  const rem = Math.min(night.rem_hours, night.hours - deep);
  const parts = [
    { key: 'deep', from: 0, to: deep, color: colors.deep },
    { key: 'rem', from: deep, to: deep + rem, color: colors.rem },
    { key: 'light', from: deep + rem, to: night.hours, color: colors.light },
  ].filter((p) => p.to > p.from);
  return (
    <G>
      {parts.map((p, i) => {
        // The top part is rounded and reaches the total; the others leave a gap above them.
        const top = i === parts.length - 1;
        const yTop = sy(p.to) + (top ? 0 : GAP / 2);
        const yBottom = sy(p.from) - (i > 0 ? GAP / 2 : 0);
        const h = Math.max(0, yBottom - yTop);
        const rr = top ? Math.min(r, h) : 0;
        return (
          <G key={p.key} testID={`sleep-${p.key}-${night.day}`}>
            <Rect x={x} y={yTop} width={width} height={h} rx={rr} fill={p.color} />
            {rr ? <Rect x={x} y={yBottom - rr} width={width} height={rr} fill={p.color} /> : null}
          </G>
        );
      })}
    </G>
  );
}

/**
 * One bar per night, hours asleep, at the day the night ends, split into deep, REM and light sleep,
 * with 7 to 9 hours shaded. Holding a bar shows bedtime, wake time, hours, the stages and the source.
 */
export function SleepNights({
  data,
  win,
  now,
  width,
  onWindowChange,
}: {
  data: Timeline;
  win: Win;
  now: number;
  width: number;
  onWindowChange: (w: Win) => void;
}) {
  const palette = useChartPalette();
  const size = useChartTextSize();
  const { left, plotW, right } = chartFrame(width, size);
  const { gesture, view, panning } = useTimeGestures(win, now, left, plotW, onWindowChange);
  const [held, setPointer] = useState<Pointer | null>(null);
  const pointer = panning ? null : held;

  // A night is drawn at the middle of the day it ends on.
  const nights = useMemo(
    () =>
      data.sleep
        .filter((n) => n.hours !== null)
        .map((n) => ({ ...n, at: parseLocal(n.day) + DAY_MS / 2, hours: n.hours! }))
        .filter((n) => n.at >= win.start && n.at - DAY_MS / 2 <= win.end),
    [data.sleep, win],
  );
  const H = Math.round(220 * (1 + (size / TEXT_SIZE - 1) / 2));
  const bottom = H - size - 12;
  const hi = Math.max(10, ...nights.map((n) => n.hours));
  const sx = (t: number) => left + ((t - win.start) / (win.end - win.start)) * plotW;
  const sy = (h: number) => PAD_TOP + (1 - h / hi) * (bottom - PAD_TOP);
  const days = (win.end - win.start) / DAY_MS;
  const barW = Math.max(2, Math.min(24, (plotW / Math.max(days, 1)) * 0.6));
  const zone = palette.zones.good!;
  const colors = stageColors(palette);
  const yticks = [0, 3, 6, 9, 12].filter((t) => t <= hi);
  const xticks = thinTicks(timeTicks(win.start, win.end, plotW, 70 * (size / TEXT_SIZE)), sx, size);

  let tip: Tip | null = null;
  let overlay: ReactNode = null;
  if (pointer && nights.length) {
    const t = win.start + ((pointer.x - left) / plotW) * (win.end - win.start);
    const n = nights.reduce((a, b) => (Math.abs(b.at - t) < Math.abs(a.at - t) ? b : a));
    tip = {
      x: sx(n.at),
      y: pointer.y,
      lines: [
        `Night to ${dayLabel(parseLocal(n.day), true)}`,
        `Asleep ${hoursText(n.hours)}`,
        n.deep_hours !== null && n.rem_hours !== null
          ? `Deep ${hoursText(n.deep_hours)}, REM ${hoursText(n.rem_hours)}`
          : 'No stages recorded',
        n.start && n.end
          ? `Bed ${clock(parseLocal(n.start))}, up ${clock(parseLocal(n.end))}`
          : 'No bedtime recorded',
        `From ${sourceName(n.source)}`,
      ],
    };
    overlay = (
      <Rect
        x={sx(n.at) - barW / 2 - 1}
        y={sy(n.hours) - 1}
        width={barW + 2}
        height={bottom - sy(n.hours) + 1}
        fill="none"
        stroke={palette.text}
        strokeWidth={1.5}
      />
    );
  }

  return (
    <View style={styles.chart}>
      <GestureDetector gesture={gesture}>
        <View ref={view} collapsable={false} testID="sleep-nights">
          <Plot
            width={left + plotW + right}
            height={H}
            label={`Hours asleep, ${nights.length} nights shown, 7 to 9 hours shaded`}
            tip={tip}
            onPointer={setPointer}
            overlay={overlay}
            testID="timeline-sleep"
          >
            <Rect
              x={left}
              y={sy(HEALTHY.hi)}
              width={plotW}
              height={sy(HEALTHY.lo) - sy(HEALTHY.hi)}
              fill={zone.color}
              fillOpacity={zone.opacity * SLEEP_ZONE_BOOST[palette.scheme]}
            />
            {yticks.map((t) => (
              <G key={t}>
                <Line
                  x1={left}
                  x2={left + plotW}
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
                  {`${t} h`}
                </SvgText>
              </G>
            ))}
            {/* The bars cover the band, so the legend names it. */}
            {nights.map((n) => (
              <NightBar
                key={n.day}
                night={n}
                x={sx(n.at) - barW / 2}
                width={barW}
                bottom={bottom}
                sy={sy}
                colors={colors}
              />
            ))}
            {/* The bars cover the band, so its edges are drawn over them. */}
            {[HEALTHY.lo, HEALTHY.hi].map((h) => (
              <Line
                key={h}
                testID={`sleep-band-edge-${h}`}
                x1={left}
                x2={left + plotW}
                y1={sy(h)}
                y2={sy(h)}
                stroke={zone.color}
                strokeWidth={1.5}
                strokeDasharray="4 3"
              />
            ))}
            {xticks.map((t) => (
              <SvgText
                key={t.t}
                x={sx(t.t)}
                y={H - 4}
                fontSize={size}
                fill={palette.textSecondary}
                textAnchor="middle"
              >
                {t.label}
              </SvgText>
            ))}
          </Plot>
        </View>
      </GestureDetector>
      <Legend
        testID="timeline-legend"
        items={[
          { name: 'Deep', color: colors.deep, kind: 'area', opacity: 1 },
          { name: 'REM', color: colors.rem, kind: 'area', opacity: 1 },
          { name: 'Light', color: colors.light, kind: 'area', opacity: 1 },
          ...(nights.some((n) => n.deep_hours === null)
            ? [
                {
                  name: 'No stages recorded',
                  color: colors.total,
                  kind: 'area' as const,
                  opacity: 1,
                },
              ]
            : []),
          { name: '7 to 9 h', color: zone.color, kind: 'area', opacity: zone.opacity * 3 },
        ]}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  chart: { gap: space.xs },
});
