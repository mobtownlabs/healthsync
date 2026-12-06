import { router } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import type { HighlightMetric } from '@/api/types';
import { AppText, Sparkline, StatusLight, Tile } from '@/components/ui';
import { formatNumber } from '@/lib/format';
import { hrefForLink } from '@/navigation/tabs';

/** "↑ 4.2 mg/dL, better", the change against the baseline in words as well as an arrow. */
export function changeText(
  m: Pick<HighlightMetric, 'change' | 'direction' | 'unit' | 'change_text'>,
): string {
  if (m.change === null || m.change === undefined) return m.change_text || 'No baseline yet';
  const arrow = m.change > 0 ? '↑' : m.change < 0 ? '↓' : '→';
  const amount = `${formatNumber(Math.abs(m.change))}${m.unit ? ` ${m.unit}` : ''}`;
  const word = m.direction ? `, ${m.direction}` : '';
  return `${arrow} ${amount}${word}`;
}

/** The same change for a screen reader, without symbols. */
function spokenChange(m: HighlightMetric): string {
  if (m.change === null || m.change === undefined) return 'no baseline yet';
  const way = m.change > 0 ? 'up' : m.change < 0 ? 'down' : 'unchanged';
  const amount = `${formatNumber(Math.abs(m.change))}${m.unit ? ` ${m.unit}` : ''}`;
  return `${way} ${amount} against the baseline${m.direction ? `, ${m.direction}` : ''}`;
}

export function HighlightTile({ metric }: { metric: HighlightMetric }) {
  const href = hrefForLink(metric.link);
  const label = [
    metric.label,
    metric.display,
    spokenChange(metric),
    metric.zone ? metric.zone.label : null,
    href ? 'Opens the details' : null,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <Tile
      testID={`highlight-${metric.key}`}
      label={metric.label}
      value={metric.display}
      accessibilityLabel={label}
      onPress={href ? () => router.push(href) : undefined}
    >
      <AppText variant="small" tone="secondary">
        {changeText(metric)}
      </AppText>
      {metric.zone ? <StatusLight level={metric.zone.level} label={metric.zone.label} /> : null}
      {metric.spark.length > 1 ? (
        <View style={styles.spark}>
          <Sparkline points={metric.spark} />
        </View>
      ) : null}
    </Tile>
  );
}

const styles = StyleSheet.create({
  spark: { marginTop: 2 },
});
