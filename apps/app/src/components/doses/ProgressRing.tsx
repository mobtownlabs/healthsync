import { View } from 'react-native';
import Svg, { Circle } from 'react-native-svg';

import { useTheme } from '@/theme';

/**
 * A ring filling from the last dose toward the next. It is a meter, not a chart: one value, read
 * out as a percentage, with the state always written next to it, so the colour is never the only
 * signal.
 */
export function ProgressRing({
  progress,
  color,
  size = 64,
  stroke = 8,
}: {
  progress: number;
  color: string;
  size?: number;
  stroke?: number;
}) {
  const theme = useTheme();
  const r = (size - stroke) / 2;
  const length = 2 * Math.PI * r;
  const p = Math.min(1, Math.max(0, progress));
  const percent = Math.round(p * 100);
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel="Time from the last dose to the next"
      accessibilityValue={{ min: 0, max: 100, now: percent, text: `${percent}%` }}
      testID="dose-ring"
    >
      <Svg width={size} height={size}>
        <Circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={theme.grid}
          strokeWidth={stroke}
          fill="none"
        />
        {p > 0 ? (
          <Circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            stroke={color}
            strokeWidth={stroke}
            fill="none"
            strokeLinecap="round"
            strokeDasharray={`${length * p} ${length}`}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        ) : null}
      </Svg>
    </View>
  );
}
