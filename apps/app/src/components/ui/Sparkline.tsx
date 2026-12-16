import { View } from 'react-native';
import Svg, { Circle, Path } from 'react-native-svg';

import { useTheme } from '@/theme';

type Point = [string, number | null];

/** SVG path data for the points, with a gap wherever a value is missing. Exported for tests. */
export function sparkPath(points: Point[], width: number, height: number, pad = 2): string {
  const values = points.map((p) => p[1]).filter((v): v is number => typeof v === 'number');
  if (values.length === 0) return '';
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const step = points.length > 1 ? (width - pad * 2) / (points.length - 1) : 0;
  let d = '';
  let pen = false;
  points.forEach(([, v], i) => {
    if (typeof v !== 'number') {
      pen = false;
      return;
    }
    const x = pad + i * step;
    const y = pad + (height - pad * 2) * (1 - (v - min) / span);
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    pen = true;
  });
  return d;
}

/**
 * A tiny trend line for a tile. It is decoration next to the numbers, which carry the meaning,
 * so screen readers skip it.
 */
export function Sparkline({
  points,
  width = 96,
  height = 28,
}: {
  points: Point[];
  width?: number;
  height?: number;
}) {
  const theme = useTheme();
  const d = sparkPath(points, width, height);
  if (!d) return null;
  const lastIndex = points.length - 1;
  const last = points[lastIndex]?.[1];
  const values = points.map((p) => p[1]).filter((v): v is number => typeof v === 'number');
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const step = points.length > 1 ? (width - 4) / (points.length - 1) : 0;
  return (
    // Hidden on the View, not the Svg: on the web an Svg passes native props on to the DOM.
    <View aria-hidden testID="sparkline">
      <Svg width={width} height={height}>
        <Path
          d={d}
          stroke={theme.series}
          strokeWidth={1.75}
          fill="none"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {typeof last === 'number' ? (
          <Circle
            cx={2 + lastIndex * step}
            cy={2 + (height - 4) * (1 - (last - min) / span)}
            r={2.5}
            fill={theme.series}
          />
        ) : null}
      </Svg>
    </View>
  );
}
