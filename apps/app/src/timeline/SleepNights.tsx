import { useMemo, useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import { GestureDetector } from 'react-native-gesture-handler';
import { G, Line, Rect, Text as SvgText } from 'react-native-svg';

import type { Timeline } from '@/api/types';
import { Legend } from '@/charts/Legend';
import { TEXT_SIZE, useChartPalette, useChartTextSize } from '@/charts/palette';
import { Plot, type Pointer, type Tip } from '@/charts/Plot';
import { DAY_MS, dayLabel, thinTicks, toBaseline } from '@/charts/scale';
import { space } from '@/theme';

import { clock, hoursText, parseLocal, timeTicks } from './format';
import { chartFrame } from './TimeChart';
import { useTimeGestures } from './useTimeGestures';
import type { Win } from './window';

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
 * One bar per night, hours asleep, at the day the night ends, with 7 to 9 hours shaded. Holding a
 * bar shows bedtime, wake time, hours and the source.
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
              fillOpacity={zone.opacity}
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
            <SvgText
              x={left + plotW - 4}
              y={sy(HEALTHY.lo) - 4}
              fontSize={size}
              fill={palette.textSecondary}
              textAnchor="end"
            >
              7 to 9 h
            </SvgText>
            {nights.map((n) => {
              const h = bottom - sy(n.hours);
              const r = Math.min(4, barW / 2, h);
              return (
                <G key={n.day}>
                  <Rect
                    x={sx(n.at) - barW / 2}
                    y={sy(n.hours)}
                    width={barW}
                    height={h}
                    rx={r}
                    fill={palette.series}
                  />
                  <Rect
                    x={sx(n.at) - barW / 2}
                    y={bottom - r}
                    width={barW}
                    height={r}
                    fill={palette.series}
                  />
                </G>
              );
            })}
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
          { name: 'Hours asleep', color: palette.series, kind: 'area', opacity: 1 },
          { name: '7 to 9 h', color: zone.color, kind: 'area', opacity: zone.opacity * 3 },
        ]}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  chart: { gap: space.xs },
});
